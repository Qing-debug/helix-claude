"""One bettercam camera per monitor behind one lock, shared by the minimap thread and the rune solver (rune plan C7, R5).

A port of Helix's `CameraWrapper` and its `burst_frame` (HX = Helix, branch `rune_solver`, `src/main.py` :18-60 in its
working tree; read 2026-11-24). Kept from HX: the names, one `threading.Lock` per camera, the lock taken per try in
`grab_frame`, the lock held for the whole burst with its deadline taken inside the lock, and the drop of adjacent
repeats. Three departures (rune plan C7, N3PC67-D6 as amended by RUNE221-PLAN-D2 -> A): every grab is
`frame_wait.grab_new_frame_stamped` (it waits inside Windows for the next new desktop image, H77) in place of
bettercam's `grab` and of `start()`/`get_latest_frame()`/`stop()`; each burst frame keeps that grab's stamp (H104); and
there is no `save_images`.

Grounded (rune plan C7 "Ground", hard rule 11; bettercam 1.0.0 as installed in `.venv`):
- The grab. `frame_wait.grab_new_frame_stamped` (`frame_wait.py:75-117`) calls `AcquireNextFrame` with
  `NEW_FRAME_TIMEOUT_MS` = 100 (:53, :95), so it sleeps inside Windows until the next new desktop image, and reads
  the stamp on the next line (:96). It gives None on the time-out, a display change, a pointer-only update or a failed
  texture query (:98-110), raises ValueError for a region outside the output before any wait (:90) and raises any other
  COM error (:103). It keeps nothing between calls: what it touches belongs to the one camera (`_duplicator`,
  `_device`, `_stagesurf`, `_processor`, :91-116), so one lock around the whole call is what makes two threads safe.
- One image, one caller. Microsoft's `IDXGIOutputDuplication::AcquireNextFrame` page
  (https://learn.microsoft.com/en-us/windows/win32/api/dxgi1_2/nf-dxgi1_2-idxgioutputduplication-acquirenextframe):
  it "Indicates that the application is ready to process the next desktop image" and returns
  "DXGI_ERROR_INVALID_CALL if the application called AcquireNextFrame without releasing the previous frame";
  `DXGI_OUTDUPL_FRAME_INFO.LastPresentTime` is zero when "the desktop image was not updated since an application last
  called" `AcquireNextFrame` (https://learn.microsoft.com/en-us/windows/win32/api/dxgi1_2/ns-dxgi1_2-dxgi_outdupl_frame_info).
  Neither page says "one caller" in words; inferred from them: both threads ask through the one duplication of the
  one camera, so each new image goes to whichever of them asks first, and while another thread calls `grab_stamped`
  in a loop the minimap thread gets about every other picture (T6 (c) measures it).
- The lock hands over. `threading.Lock` is a `PyMutex` (CPython 3.14, `Modules/_threadmodule.c`, `lockobject`), and
  on release a waiter that has waited longer than `TIME_TO_BE_FAIR_NS` (1 ms) is handed the lock directly
  (`Python/lock.c`, `mutex_unpark`: `should_be_fair`, `handed_off`). So a thread that waits through another's grab gets
  the lock at that grab's end, before the holder can take it again: a burst starts within one minimap wait of being
  asked for, and the minimap thread takes the lock back when the burst lets go (`test_vision_camera.py`, test 2).
- The one unbounded case. While bettercam's output is lost, `_on_output_change` sleeps 0.1 s (`bettercam.py:97`) and
  retries `while True` on COMError (:108-114); `frame_wait` calls it inside the grab (`frame_wait.py:100-102`), so
  under the lock: a burst then overruns its deadline and the minimap thread waits with it, as it stalls today.
- Copies. In BGR mode bettercam converts with `cv2.cvtColor` into an array of its own and unmaps the surface after it
  (`frame_wait.py:114-116`), so a frame is not a view of bettercam's buffer; but a region's frame is a column view of
  a strip as wide as the screen (`bettercam/processor/numpy_processor.py:78-79`), so the burst keeps `frame.copy()`.
- One camera per monitor. `bettercam.create` returns the camera it already made for the same `(device_idx,
  output_idx)` (`bettercam/__init__.py:57-68`) and remembers it only weakly (:24, `WeakValueDictionary`), so the
  wrapper keeps the camera referenced and `get_camera`'s table keeps one wrapper, so one lock, per monitor.

The lock's rules: `grab_stamped` holds it for one wait (up to 100 ms), never across two tries; `grab_frame` takes it
per try; `burst_frame` holds it for the whole burst (`duration_s`, plus at most one wait); `ensure` and `renew` (the
capture's first try and its restarts, H156) hold it while they make a camera, so they wait for a grab or burst in flight;
the only sleep in there is bettercam's own 0.1 s (`bettercam/__init__.py:82`). Never call the camera while
holding `minimap_frame_lock` or any other lock. Windows only, as `vision.py` is: `frame_wait` loads comtypes and
bettercam at module level.
"""
import threading
import time
import weakref

import bettercam
import numpy as np

import src.vision.frame_wait as frame_wait


NO_CAMERA_TEXT = "the screen capture is making its camera again after a break"  # a grab's OSError while there is no working camera
OLD_CAMERA_TEXT = "the old screen camera was still in use, so no new one could be made"  # `renew`'s OSError (INT1R M1)


class CameraWrapper:
    """One bettercam camera and the lock every grab of it takes (HX `src/main.py` :18-21).

    The wrapper outlives its camera: the capture's restart (`vision.capture_with_restarts`, H156) calls `renew`, which
    swaps a new bettercam camera in under the lock, so the rune solver, which holds the wrapper, grabs with the new one.
    """

    def __init__(self, cam, make=None) -> None:
        self._cam = cam  # a bettercam camera, or None before the first is made; in tests any object (the grab is patched)
        self._make = make  # makes a new camera for the same monitor (`ensure`, `renew`); `get_camera` hands it
        self._dropped = None  # a weakref to the camera `renew` let go of, until `_new` has made another one
        self.lock = threading.Lock()

    def ensure(self) -> None:
        """Make the camera if the wrapper holds none, under the lock. A raise of `make` comes out; there is still none."""
        with self.lock:
            if self._cam is None:
                self._cam = self._new()

    def renew(self) -> None:
        """Swap in a new camera for this monitor, under the lock (the capture's restart, H156).

        It waits for a grab or burst in flight to end. The wrapper holds the only lasting reference to its camera, so
        dropping it here lets the old camera's `__del__` release its desktop duplication before `make` runs: bettercam's
        `create` returns the camera it already has for the output while that one is alive (`bettercam/__init__.py:22`,
        :57-68), and Windows allows one duplication per output per process. If `make` raises, the wrapper has no camera
        until the next `renew` and every grab raises `OSError(NO_CAMERA_TEXT)`.

        Another thread can still hold the old camera for a moment: a rune grab that failed on it too, whose traceback
        lives until its handler ends. `make` then hands the old, broken one back; it is let go and `renew` raises
        `OSError(OLD_CAMERA_TEXT)`, a break like any other. The old one stays refused, by the next `renew` or `ensure`
        too, until `make` gives a different camera, so no grab reaches it again (INT1R M1, INT2R m1).
        """
        with self.lock:
            if self._cam is not None:
                self._dropped = weakref.ref(self._cam)
            self._cam = None
            self._cam = self._new()

    def _new(self):
        """A camera from `make`, never the one `renew` let go of (`OSError(OLD_CAMERA_TEXT)`). Called under the lock."""
        if self._make is None:
            raise RuntimeError("this camera wrapper cannot make a new camera")
        cam = self._make()
        if self._dropped is not None and cam is self._dropped():
            del cam  # or this raise's own traceback would keep it alive
            raise OSError(OLD_CAMERA_TEXT)
        self._dropped = None
        return cam

    def _live(self):
        """The camera, or `OSError(NO_CAMERA_TEXT)` while there is none that works. Called under the lock.

        None works before the first is made, after a `renew` that raised, and when bettercam's rebuild after a lost output
        broke part way: `_on_output_change` drops the duplicator (`bettercam.py:98`, `core/duplicator.py` `release`)
        before the steps that can raise, and a grab on that camera would be an AttributeError (INT1R M2).
        """
        duplicator = getattr(self._cam, "_duplicator", None)  # a test's stand-in camera has none
        if self._cam is None or (duplicator is not None and duplicator.duplicator is None):
            raise OSError(NO_CAMERA_TEXT)
        return self._cam

    def grab_stamped(self, region_of_interest: tuple[int, int, int, int] | None = None) -> tuple[np.ndarray, int] | None:
        """One waiting try under the lock: `(BGR frame, t_ns)` or None, as `frame_wait.grab_new_frame_stamped` gives.

        `t_ns` is frame_wait's stamp, `perf_counter_ns` when Windows handed the image over, the clock of
        `SharedInfo.minimap_frame_ns`. No retry, no sleep, no catch: a bad region's ValueError and COM errors come out.
        """
        with self.lock:
            return frame_wait.grab_new_frame_stamped(self._live(), region_of_interest)

    def grab_frame(self, region_of_interest: tuple[int, int, int, int] | None = None) -> np.ndarray:
        """The next frame, without its stamp: `grab_stamped` again until it gives one (HX :24-32).

        The lock is taken per try, never across the loop: on a still screen every try is None, and a lock kept across
        the loop would never be let go. No sleep between tries: the wait is inside the grab.
        """
        while True:
            got = self.grab_stamped(region_of_interest)
            if got is not None:
                return got[0]

    def burst_frame(self, region_of_interest: tuple[int, int, int, int], duration_s: float) -> list[tuple[np.ndarray, int]]:
        """Every new picture of the region for `duration_s`, as `(BGR copy, t_ns)` in capture order (HX :34-49).

        Holds the lock for the whole burst and takes frame_wait's waiting grab until the deadline, with no sleep and
        no poll of its own, so it ends within one wait of its deadline (at most `NEW_FRAME_TIMEOUT_MS` late; not while
        bettercam's output is lost, module docstring). An exception from the grab comes out and the lock is let go.
        """
        frames: list[tuple[np.ndarray, int]] = []
        with self.lock:
            cam = self._live()
            deadline = time.perf_counter() + duration_s
            while time.perf_counter() < deadline:
                got = frame_wait.grab_new_frame_stamped(cam, region_of_interest)
                if got is None:
                    continue
                frame, t_ns = got
                # HX's comment (src/main.py :42-45), for its ring buffer: "get_latest_frame hands back the newest ring
                # slot, so reading faster than the screen repaints returns the same frame again (measured: 82 grabs,
                # 62 distinct). Those repeats are always adjacent - the ring head only moves forward - so comparing
                # against the last kept frame catches them all. A frame that looks the same again LATER is a real
                # observation in time and is deliberately kept." Here every grab is a new desktop image, but one that
                # changed only outside the region gives an equal crop, and it is dropped the same way.
                if not frames or not np.array_equal(frame, frames[-1][0]):
                    frames.append((frame.copy(), t_ns))
        return frames


_cameras: dict[tuple[int, int], CameraWrapper] = {}
_cameras_lock = threading.Lock()


def get_camera(device_idx: int = 0, output_idx: int = 1, *, make: bool = True) -> CameraWrapper:
    """The one wrapper for this monitor, its camera made on the first call with the call `vision.py` made before C7.

    bettercam already returns the same camera for the same output, so two wrappers would be two locks over one camera.
    With `make=False` a wrapper that has no camera yet comes back as it is: the capture thread makes the camera inside
    its first try (`vision.capture_with_restarts`), so a first camera that cannot be made is a break like any other
    (H156; INT1R M3, M4).
    """
    with _cameras_lock:
        key = (device_idx, output_idx)
        wrapper = _cameras.get(key)
        if wrapper is None:
            def create():  # looked up when called, so a test's patch of `bettercam.create` reaches `renew` too
                return bettercam.create(device_idx=device_idx, output_idx=output_idx, output_color="BGR")

            wrapper = _cameras[key] = CameraWrapper(None, create)
    if make:
        wrapper.ensure()  # outside `_cameras_lock`: it takes the camera's own lock
    return wrapper

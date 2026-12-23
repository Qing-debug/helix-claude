// Stand-ins for everything Helix_BLE.ino takes from its libraries, so that executor_sim.cpp can run the whole sketch on
// the PC: the clock, the FreeRTOS queue, Serial, NimBLE and BleKeyboard. Only what the sketch uses. One thread:
// `sim::tick` moves the clock and runs what is due (a write from the PC, a lost link) in the middle of whatever the
// sketch is doing, as the Bluetooth task does on the board.
// BleKeyboard::begin copies the order of the library's (NimBleKeyboard.cpp): PnP ID, onStarted, advertising.
#pragma once

#include <stdint.h>
#include <string.h>

#include <algorithm>
#include <cstdarg>
#include <cstdio>
#include <deque>
#include <functional>
#include <map>
#include <memory>
#include <random>
#include <string>
#include <utility>
#include <vector>

namespace sim {
using Bytes = std::vector<uint8_t>;
inline std::mt19937 rng(1);

// ---- the clock, in us, and what happens at a set time
struct Event { int64_t t; std::function<void()> run; };
inline int64_t now = 0;
inline std::deque<Event> events;   // in order of time
inline bool in_event = false;      // code running now is the Bluetooth task's
inline void tick(int64_t us) {
  const int64_t end = now + us;
  while (!in_event && !events.empty() && events.front().t <= end) {
    const Event event = std::move(events.front());
    events.pop_front();
    now = std::max(now, event.t);
    in_event = true;
    event.run();
    in_event = false;
  }
  now = std::max(now, end);
}

// ---- every notify the sketch tries, and what became of it
struct Notify { int64_t t; uint16_t peer; uint16_t attr; Bytes data; int rc; bool from_event; };
inline std::vector<Notify> notifies;
inline bool link_up = true;
inline int64_t refuse_from = -1, refuse_until = -1;   // NimBLE has no buffer in this time
inline int notify(uint16_t peer, uint16_t attr, const uint8_t* data, size_t len) {
  tick(5);
  const int rc = !link_up ? 7 /* BLE_HS_ENOTCONN */ : now >= refuse_from && now < refuse_until ? 6 /* ENOMEM */ : 0;
  notifies.push_back({now, peer, attr, Bytes(data, data + len), rc, in_event});
  return rc;
}

inline std::string serial;          // what the sketch printed, while serial_on
inline bool serial_on = false;
inline bool with_pnp = true;        // false: the library has no PnP ID characteristic
inline Bytes pnp_of_library;        // the bytes BleKeyboard::begin made, before the sketch's onStarted
inline Bytes pnp_when_advertising;  // what a PC can read from the first moment on
}  // namespace sim

// ---- Arduino and ESP-IDF
inline int64_t esp_timer_get_time() { sim::tick(3); return sim::now; }
inline unsigned long millis() { return (unsigned long)(sim::now / 1000); }
inline void delay(int ms) { sim::tick(ms * 1000); }
inline uint32_t esp_random() { return (uint32_t)sim::rng(); }
struct SerialPort {
  explicit operator bool() const { return true; }
  void begin(int) {}
  void setTxTimeoutMs(int) {}
  void printf(const char* format, ...) {
    if (!sim::serial_on) return;
    char line[512];
    va_list args;
    va_start(args, format);
    vsnprintf(line, sizeof(line), format, args);
    va_end(args);
    sim::serial += line;
  }
  void println(const char* s) { printf("%s\n", s); }
  void println(unsigned long n) { printf("%lu\n", n); }
};
inline SerialPort Serial;

// ---- FreeRTOS: 1 tick = 1 ms, as in the esp32 core
using portMUX_TYPE = int;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(mux) (void)(mux)
#define portEXIT_CRITICAL(mux) (void)(mux)
#define pdTRUE 1
#define pdMS_TO_TICKS(ms) (ms)
inline void vTaskDelay(int ticks) { sim::tick((sim::now / 1000 + ticks) * 1000 - sim::now); }   // to a tick's edge
struct Queue { size_t length, item_size; std::deque<sim::Bytes> items; };
using QueueHandle_t = Queue*;
inline QueueHandle_t xQueueCreate(size_t length, size_t item_size) { return new Queue{length, item_size, {}}; }
inline int xQueueSendToBack(QueueHandle_t q, const void* item, int) {
  if (q->items.size() >= q->length) return 0;
  const uint8_t* p = static_cast<const uint8_t*>(item);
  q->items.emplace_back(p, p + q->item_size);
  return pdTRUE;
}
inline int xQueueReceive(QueueHandle_t q, void* item, int ticks) {
  const int64_t end = sim::now + ticks * 1000;
  while (q->items.empty() && sim::now < end) {   // wakes at the write, not at the end of the wait
    sim::tick(sim::events.empty() ? end - sim::now
                                  : std::clamp<int64_t>(sim::events.front().t - sim::now, 1, end - sim::now));
  }
  if (q->items.empty()) return 0;
  memcpy(item, q->items.front().data(), q->item_size);
  q->items.pop_front();
  return pdTRUE;
}

// ---- NimBLE
#define CONFIG_BT_NIMBLE_MAX_CONNECTIONS 3
#define BLE_HS_CONN_HANDLE_NONE 0xFFFF
#define BLE_HS_ENOMEM 6
#define BLE_HS_IO_NO_INPUT_OUTPUT 3
enum NIMBLE_PROPERTY { READ = 2, WRITE = 8, NOTIFY = 16 };
constexpr int operator|(NIMBLE_PROPERTY a, NIMBLE_PROPERTY b) { return (int)a | (int)b; }

struct os_mbuf { sim::Bytes data; };
inline os_mbuf* ble_hs_mbuf_from_flat(const void* p, size_t n) {
  const uint8_t* b = static_cast<const uint8_t*>(p);
  return new os_mbuf{sim::Bytes(b, b + n)};
}
inline int ble_gattc_notify_custom(uint16_t peer, uint16_t attr, os_mbuf* m) {   // frees m on every path
  const int rc = sim::notify(peer, attr, m->data.data(), m->data.size());
  delete m;
  return rc;
}

struct NimBLEUUID {
  std::string name;
  explicit NimBLEUUID(uint16_t n) : name(std::to_string(n)) {}
  NimBLEUUID(const char* s) : name(s) {}
};
struct NimBLEAttValue {
  sim::Bytes bytes;
  size_t length() const { return bytes.size(); }
  const uint8_t* data() const { return bytes.data(); }
};
struct NimBLEConnInfo {
  uint16_t handle = BLE_HS_CONN_HANDLE_NONE;
  uint16_t getConnHandle() const { return handle; }
  uint16_t getConnInterval() const { return 12; }   // 15 ms
  uint16_t getConnLatency() const { return 0; }
  uint16_t getConnTimeout() const { return 100; }
  uint16_t getMTU() const { return 247; }
  bool isBonded() const { return true; }
  bool isEncrypted() const { return true; }
  bool isAuthenticated() const { return false; }
};
struct NimBLECharacteristic;
struct NimBLECharacteristicCallbacks {
  virtual ~NimBLECharacteristicCallbacks() = default;
  virtual void onWrite(NimBLECharacteristic*, NimBLEConnInfo&) {}
  virtual void onSubscribe(NimBLECharacteristic*, NimBLEConnInfo&, uint16_t) {}
};
struct NimBLEDescriptor {
  NimBLEAttValue value;
  NimBLEAttValue getValue() const { return value; }
};
struct NimBLECharacteristic {
  std::string uuid;
  uint16_t handle;
  NimBLEAttValue value;
  std::unique_ptr<NimBLEDescriptor> report_reference;   // 0x2908
  NimBLECharacteristicCallbacks* callbacks = nullptr;
  uint16_t getHandle() const { return handle; }
  NimBLEAttValue getValue() const { return value; }
  void setValue(const uint8_t* data, size_t len) { value.bytes.assign(data, data + len); }
  void setCallbacks(NimBLECharacteristicCallbacks* c) { callbacks = c; }
  NimBLEDescriptor* getDescriptorByUUID(const NimBLEUUID& u) const {
    return u.name == NimBLEUUID((uint16_t)0x2908).name ? report_reference.get() : nullptr;
  }
  bool notify(const uint8_t* data, size_t len, uint16_t peer) { return sim::notify(peer, handle, data, len) == 0; }
};
struct NimBLEService {
  std::deque<NimBLECharacteristic> characteristics;
  NimBLECharacteristic* createCharacteristic(const NimBLEUUID& u, int) {
    static uint16_t handles = 0;
    characteristics.push_back({u.name, ++handles, {}, nullptr});
    return &characteristics.back();
  }
  NimBLECharacteristic* getCharacteristic(const NimBLEUUID& u, uint16_t instance = 0) {
    for (auto& c : characteristics) if (c.uuid == u.name && instance-- == 0) return &c;
    return nullptr;
  }
};
struct NimBLEAdvertising { void start() {} };
struct NimBLEServer {
  std::map<std::string, NimBLEService> services;
  NimBLEAdvertising advertising;
  NimBLEService* createService(const NimBLEUUID& u) { return &services[u.name]; }
  NimBLEService* getServiceByUUID(const NimBLEUUID& u) {
    const auto it = services.find(u.name);
    return it == services.end() ? nullptr : &it->second;
  }
  NimBLEConnInfo getPeerInfoByHandle(uint16_t handle) { NimBLEConnInfo i; i.handle = handle; return i; }
  void updateConnParams(uint16_t, int, int, int, int) {}
  unsigned getConnectedCount() { return 1; }
  NimBLEAdvertising* getAdvertising() { return &advertising; }
};
struct NimBLEServerCallbacks {
  virtual ~NimBLEServerCallbacks() = default;
  virtual void onConnect(NimBLEServer*, NimBLEConnInfo&) {}
  virtual void onDisconnect(NimBLEServer*, NimBLEConnInfo&, int) {}
  virtual void onAuthenticationComplete(NimBLEConnInfo&) {}
  virtual void onConnParamsUpdate(NimBLEConnInfo&) {}
  virtual void onMTUChange(uint16_t, NimBLEConnInfo&) {}
};
struct NimBLEDevice {
  static NimBLEServer* getServer() { static NimBLEServer server; return &server; }
  static void setSecurityAuth(bool, bool, bool) {}
  static void setSecurityIOCap(int) {}
  static int getNumBonds() { return 1; }
};

// ---- the keyboard library
class BleKeyboard : public NimBLEServerCallbacks {
  uint16_t vid = 0x05ac, pid = 0x820a, version = 0x0210;   // the library's own: Apple's

 public:
  void setName(const std::string&) {}
  void setDelay(uint32_t) {}
  void set_vendor_id(uint16_t v) { vid = v; }
  void set_product_id(uint16_t v) { pid = v; }
  void set_version(uint16_t v) { version = v; }
  virtual void onStarted(NimBLEServer*) {}
  void begin() {
    NimBLEServer* server = NimBLEDevice::getServer();
    NimBLEService* hid = server->createService(NimBLEUUID((uint16_t)0x1812));
    const uint8_t references[3][2] = {{1, 2}, {1, 1}, {2, 1}};   // {report id, 1 input or 2 output}: keys, LEDs, media
    for (const auto& r : references) {
      hid->createCharacteristic(NimBLEUUID((uint16_t)0x2A4D), NOTIFY)->report_reference.reset(
          new NimBLEDescriptor{{sim::Bytes(r, r + 2)}});
    }
    NimBLEService* info = server->createService(NimBLEUUID((uint16_t)0x180A));
    const NimBLEUUID pnp((uint16_t)0x2A50);
    const uint8_t id[7] = {2, (uint8_t)vid, (uint8_t)(vid >> 8), (uint8_t)pid, (uint8_t)(pid >> 8),
                           (uint8_t)version, (uint8_t)(version >> 8)};
    sim::pnp_of_library.assign(id, id + 7);
    if (sim::with_pnp) info->createCharacteristic(pnp, READ)->setValue(id, sizeof(id));
    onStarted(server);
    sim::pnp_when_advertising = sim::with_pnp ? info->getCharacteristic(pnp)->value.bytes : sim::Bytes();
  }
};

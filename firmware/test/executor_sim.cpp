// Runs the sketch itself on the PC: Helix_BLE.ino is included whole, over the stand-ins in stubs/. First the start-up
// (the identity a PC reads, the boot lines), then random scenarios of the command queue and the executor: PLAYs,
// RELEASE_ALLs and PINGs at any moment, up to 8 at once (the queue holds 4), and in turn a lost link, notifies refused
// for up to 25 ms (less than notify_retry::WINDOW_US) and a PC that has not subscribed to the keyboard.
// What must hold is spec DES-B4 2.5, written out here once more and not taken from the sketch:
//   - every report is the right one, at most 1 ms late, and DONE tells its lateness;
//   - a RELEASE_ALL lifts every key within 2 ms, a PLAY that is cut or refused ends with an all-up, no key stays down;
//   - every command gets exactly one final answer; the count of queued releases goes back to 0;
//   - after a lost link the board gives up at once, and the next connection works.
// One thread and a made-up clock (stubs/NimBleKeyboard.h): not the real Bluetooth stack, not two tasks at a time.
// Not named test_*.cpp, because tests/input/test_firmware_host.py builds those without stubs/.
// tests/input/test_firmware_executor.py builds and runs it. By hand (Git Bash, repo root in $REPO):
//   g++ -std=c++17 -O2 -Wall -Werror -I$REPO/firmware/test/stubs -I$REPO/firmware/Helix_BLE
//       $REPO/firmware/test/executor_sim.cpp -o $REPO/firmware/build/executor_sim.exe
//   $REPO/firmware/build/executor_sim.exe [number of scenarios, default 200000]
// Prints ALL PASS and exits 0 on success; prints the first failures, each with its scenario, and exits 1 otherwise.
#include "Helix_BLE.ino"

#include <cstdlib>

using sim::Bytes;

static long g_failures = 0, g_scenario = -1;
#define CHECK(cond, ...)                                          \
  do {                                                            \
    if (!(cond) && ++g_failures <= 10) {                          \
      std::printf("FAIL scenario %ld, line %d: ", g_scenario, __LINE__); \
      std::printf(__VA_ARGS__);                                   \
      std::printf("\n");                                          \
    }                                                             \
  } while (0)

static const Bytes ZERO(8, 0);
static NimBLEServer* const server = NimBLEDevice::getServer();
static NimBLEConnInfo pc;
static uint32_t pick(uint32_t n) { return (uint32_t)(sim::rng() % n); }
static bool printed(const char* text) { return sim::serial.find(text) != std::string::npos; }

static void start_up() {
  sim::serial_on = true;
  sim::with_pnp = false;   // a library that keeps its PnP ID elsewhere: said, and the keyboard still starts
  setup();
  CHECK(printed("ERROR PnP ID not found\n"), "no word about the missing PnP ID:\n%s", sim::serial.c_str());
  CHECK(printed("BONDS=1\n"), "the start did not go on without the PnP ID:\n%s", sim::serial.c_str());
  CHECK((sim::pnp_of_library == Bytes{0x02, 0xE5, 0x02, 0x00, 0x00, 0x00, 0x02}),
        "the library was not given our numbers before begin()");
  server->services.clear();
  sim::serial.clear();

  sim::with_pnp = true;   // as on the board
  setup();
  CHECK(sim::serial == "Starting NimBLE work! wire=2\nHID input report found\nBONDS=1\n", "boot lines:\n%s",
        sim::serial.c_str());
  CHECK((sim::pnp_when_advertising == Bytes{0x01, 0xE5, 0x02, 0x00, 0x00, 0x00, 0x02}), "wrong PnP ID");
  sim::serial_on = false;
}

struct Sent {
  uint8_t op;
  Bytes frame;
  uint8_t bad = 0;             // the reason with which the board must refuse it: 1 version, 2 length, 3 schedule
  std::vector<Bytes> want;     // the report of each step
  std::vector<int64_t> due;    // us after t0
  int64_t arrived = -1;
  int answers = 0;
  bool queued = true;          // false: refused with QUEUE_FULL
};

// A schedule of 2 to 16 random events, at most six keys down, all up at the end; the reports by this file's own rule:
// modifiers as bits of byte 0, the other keys from byte 2 on in the order pressed.
static void make_play(Sent& s) {
  static const uint8_t CODES[] = {0x50, 0x4F, 0x52, 0x51, 0x08, 0x7A, 0x2C, 0x78, 0x1E, 0x38, 0x3A, 0x79};
  const int n = 2 * (1 + (int)pick(8));
  s.frame.push_back((uint8_t)n);
  std::vector<uint8_t> down;
  int64_t t = 0;
  for (int left = n; left > 0; --left) {
    const bool up = (int)down.size() == left || down.size() == 6 || (!down.empty() && pick(2));
    uint8_t code;
    if (up) {
      const auto it = down.begin() + pick((uint32_t)down.size());
      code = *it;
      down.erase(it);
    } else {
      do code = CODES[pick(sizeof(CODES))]; while (std::find(down.begin(), down.end(), code) != down.end());
      down.push_back(code);
    }
    const uint32_t delta = pick(4) ? pick(900) : 0;   // 0.1 ms
    t += delta * 100;
    s.frame.insert(s.frame.end(), {(uint8_t)delta, (uint8_t)(delta >> 8), (uint8_t)(code | (up ? 0 : 0x80))});
    Bytes report(8, 0);
    int place = 2;
    for (const uint8_t c : down) {
      if (c >= 0x78) report[0] |= (uint8_t)(1 << (c - 0x78));
      else report[place++] = c;
    }
    s.want.push_back(report);
    s.due.push_back(t);
  }
  const uint32_t spoil = pick(48);
  if (spoil < 3) {   // a key let go twice
    s.bad = 3;
    s.frame[s.frame.size() - 4] = s.frame.back();
  } else if (spoil == 3) {   // bytes behind a good schedule, up to far more than a command may have
    s.bad = 2;
    s.frame.resize(s.frame.size() + 1 + pick(200));
  } else if (spoil == 4) {   // a PC program of version 1
    s.bad = 1;
    s.frame[0] = 1;
  }
}

struct Report { int64_t t; Bytes data; };
static struct { long ok, aborted, refused, bad, unsubscribed, full, pongs, lost; int64_t lift; } g_seen;

// The final answer `a` to `s`, and the reports that went out since the answer before it.
static void judge(const Sent& s, const sim::Notify& a, uint32_t t0, const std::vector<Report>& reports, bool refusing,
                  bool subscribed) {
  if (a.data[1] == 0x83) {
    CHECK(a.data[4] == (s.bad ? s.bad : 6) && (s.bad || (s.op == 1 && !subscribed)), "REJECTED %d", a.data[4]);
    CHECK(reports.empty(), "a refused command sent a report");
    ++(s.bad ? g_seen.bad : g_seen.unsubscribed);
    return;
  }
  const int status = a.data[4], n = a.data[12];
  if (s.op == 2) {
    CHECK(status == 0 && reports.size() == 1 && reports[0].data == ZERO, "RELEASE_ALL: status %d, %zu reports", status,
          reports.size());
    return;
  }
  // Are the reports exactly the schedule's first `steps`, and after them one all-up if `then_all_up`?
  const auto went_out = [&](size_t steps, bool then_all_up) {
    if (steps > s.want.size() || reports.size() != steps + then_all_up) return false;
    for (size_t i = 0; i < steps; ++i) if (reports[i].data != s.want[i]) return false;
    return !then_all_up || reports.back().data == ZERO;
  };
  if (status == 0) {
    ++g_seen.ok;
    CHECK(n == (int)s.want.size() && went_out(n, false), "OK after %d of %zu steps, but not with the right reports", n,
          s.want.size());
    for (size_t i = 0; i < reports.size() && i < s.due.size() && !refusing; ++i) {
      const int64_t late = reports[i].t - (t0 + s.due[i]);
      CHECK(late >= 0 && late < 1000, "report %zu is %lld us late", i, (long long)late);
      const int64_t told = a.data[13 + 2 * i] | a.data[14 + 2 * i] << 8;
      CHECK(late >= told && late - told <= 20, "report %zu is %lld us late, DONE says %lld", i, (long long)late,
            (long long)told);
    }
  } else if (status == 1) {
    ++g_seen.refused;
    CHECK(refusing && a.data[6] == 6 && n == a.data[5] + 1 && went_out(a.data[5], true),
          "refused at step %d: not the reports before it and then one all-up", a.data[5]);
  } else {
    ++g_seen.aborted;
    CHECK(status == 3 && a.data[5] == 0xFF, "status %d", status);
    // refusing: the one try of this all-up may have been refused; the RELEASE_ALL behind it tries again
    const bool down = n > 0 && n <= (int)s.want.size() && s.want[n - 1] != ZERO;
    CHECK(went_out(n, down) || (refusing && went_out(n, false)), "cut after %d steps with %s: %zu reports", n,
          down ? "a key down, not lifted" : "all keys up", reports.size());
  }
}

static void scenario(NimBLECharacteristic* command) {
  sim::rng.seed((uint32_t)g_scenario + 1);
  sim::now = 1000 + pick(5000);
  sim::notifies.clear();
  sim::link_up = true;
  sim::refuse_from = sim::refuse_until = -1;
  const bool losing = g_scenario % 4 == 1, refusing = g_scenario % 4 == 2, subscribed = pick(16) != 0;
  const bool burst = pick(6) == 0;
  bleKeyboard.onConnect(server, pc);
  if (subscribed) inputReport->callbacks->onSubscribe(inputReport, pc, 1);

  std::vector<Sent> sent(1 + pick(burst ? 8 : 4));
  int64_t t = sim::now;
  for (size_t i = 0; i < sent.size(); ++i) {
    Sent& s = sent[i];
    const uint32_t kind = pick(8);
    s.op = kind == 0 ? 3 : i > 0 && kind < 4 ? 2 : 1;
    s.frame = {2, s.op, (uint8_t)i, 0x5A};
    if (s.op == 1) make_play(s);
    if (s.op == 3 && pick(8) == 0) s.frame[0] = s.bad = 1;   // refused by loop(), not answered by onWrite
    t += pick(burst ? 300 : 120000);
    sim::events.push_back({t, [&s, command] {
      if (!sim::link_up) return;
      s.arrived = sim::now;
      command->value.bytes = s.frame;
      command->callbacks->onWrite(command, pc);
      if (cmdQueue->items.empty()) return;
      QueueItem item;
      memcpy(&item, cmdQueue->items.back().data(), sizeof(item));
      CHECK(item.len <= sizeof(item.bytes), "onWrite wrote %u bytes into %zu", item.len, sizeof(item.bytes));
    }});
  }
  const int64_t lost_at = losing ? sim::now + pick(250000) : INT64_MAX;
  if (losing) {
    const auto after = std::find_if(sim::events.begin(), sim::events.end(),
                                    [&](const sim::Event& e) { return e.t > lost_at; });
    sim::events.insert(after, {lost_at, [] { sim::link_up = false; bleKeyboard.onDisconnect(server, pc, 520); }});
    ++g_seen.lost;
  }
  if (refusing) {
    sim::refuse_from = sim::now + pick(200000);
    sim::refuse_until = sim::refuse_from + pick(25000);
  }
  while (!sim::events.empty() || !cmdQueue->items.empty()) loop();
  if (!losing) bleKeyboard.onDisconnect(server, pc, 520);

  std::vector<Report> since;   // reports delivered since the last final answer
  Bytes keyboard = ZERO;       // what the PC saw last
  std::vector<int64_t> lifts;
  uint32_t t0 = 0;
  for (const sim::Notify& n : sim::notifies) {
    CHECK(n.peer == pc.handle && n.t - lost_at <= 2000, "sent %lld us after the link was lost",
          (long long)(n.t - lost_at));
    if (n.attr == inputReport->handle) {
      CHECK(!n.from_event && n.data.size() == 8 && subscribed | (n.data == ZERO), "a report that must not be");
      if (n.rc != 0) continue;
      keyboard = n.data;
      since.push_back({n.t, n.data});
      if (n.data == ZERO) lifts.push_back(n.t);
      continue;
    }
    CHECK(n.attr == pResponseChar->handle && n.data.size() >= 5 && n.data[0] == 2 && n.data[2] < sent.size() &&
          n.data[3] == 0x5A, "an answer to nothing");
    if (g_failures) return;   // the checks below index by it
    Sent& s = sent[n.data[2]];
    if (n.from_event) {   // from onWrite: one try, which may be refused
      const bool ping = s.op == 3 && !s.bad;
      CHECK(n.data[1] == (ping ? 0x84 : 0x83) && (ping || n.data[4] == 4), "onWrite answered %02x", n.data[1]);
      if (n.data[1] == 0x84) {   // the PC refuses to start on a wrong one: interval, latency, time-out, MTU, flags
        const Bytes facts = {12, 0, 0, 0, 100, 0, 247, 0, (uint8_t)(subscribed ? 1 | 2 | 8 : 1 | 2)};
        CHECK(n.data.size() == 17 && std::equal(facts.begin(), facts.end(), n.data.begin() + 4), "a wrong PONG");
      }
      ++(n.data[1] == 0x84 ? g_seen.pongs : g_seen.full);
      ++s.answers;
      s.queued = false;
    } else if (n.rc == 0 && n.data[1] == 0x81) {
      CHECK(since.empty(), "%zu reports before ACCEPTED", since.size());
      memcpy(&t0, &n.data[4], 4);
      CHECK(refusing || (t0 + 100 >= n.t && t0 < n.t + 15000), "start %lld us after ACCEPTED", (long long)(t0 - n.t));
    } else if (n.rc == 0) {
      ++s.answers;
      judge(s, n, t0, since, refusing, subscribed);
      since.clear();
    }
  }
  CHECK(abortRequested.load() == 0, "%d releases still counted", abortRequested.load());
  for (const Sent& s : sent) {
    CHECK(losing ? s.answers <= 1 : s.answers == 1, "command %d got %d final answers", s.op, s.answers);
    if (losing || refusing || s.op != 2 || !s.queued) continue;
    const auto lift = std::find_if(lifts.begin(), lifts.end(), [&](int64_t at) { return at >= s.arrived; });
    CHECK(lift != lifts.end() && *lift - s.arrived < 2000, "no all-up within 2 ms of RELEASE_ALL");
    if (lift != lifts.end()) g_seen.lift = std::max(g_seen.lift, *lift - s.arrived);
  }
  CHECK(losing || (since.empty() && keyboard == ZERO), "a key is still down at the end");
}

int main(int argc, char** argv) {
  const long scenarios = argc > 1 ? std::atol(argv[1]) : 200000;
  pc.handle = 5;
  start_up();
  NimBLECharacteristic* command = server->getServiceByUUID(SERVICE_UUID)->getCharacteristic(KEYBOARDINPUTCHARACTERISTIC_UUID);
  for (g_scenario = 0; g_scenario < scenarios && g_failures == 0; ++g_scenario) scenario(command);
  CHECK(scenarios < 1000 || (g_seen.ok && g_seen.aborted && g_seen.refused && g_seen.bad && g_seen.unsubscribed &&
                             g_seen.full && g_seen.pongs && g_seen.lost), "a kind of outcome never came up");
  std::printf("%ld scenarios. PLAYs: %ld played, %ld cut, %ld with a refused report, %ld bad, %ld not subscribed; %ld "
              "commands on a full queue, %ld PINGs, %ld lost links; slowest all-up after RELEASE_ALL %lld us\n",
              g_scenario, g_seen.ok, g_seen.aborted, g_seen.refused, g_seen.bad, g_seen.unsubscribed, g_seen.full,
              g_seen.pongs, g_seen.lost, (long long)g_seen.lift);
  if (g_failures) return 1;
  std::printf("ALL PASS\n");
  return 0;
}

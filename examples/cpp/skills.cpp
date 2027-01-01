// A fully synthetic two-resource run. The task board supplies two bounded orders once.
// Both providers can continue locally after the one-slot advisor goes away.
#include <array>
#include <cstdio>
#include <cstdlib>
#include <weftlark/runtime.hpp>

using namespace weftlark;

namespace {
void expect(bool ok) {
    if (!ok) std::abort();
}

struct SimulatedDevice final : Platform {
    unsigned writes{};
    bool try_write(const Write&) noexcept override {
        ++writes;
        return true;
    }
    void on_barrier(const Key&, Time, Phase, Cause) noexcept override {
        // No physical device or queued commands here. A real adapter owns the exit response.
    }
};

// Each table belongs to the local provider and is versioned with the skill.
// A controller, embedded interpreter or learned policy can implement the same interface.
class Program final : public LocalSkill {
    Skill skill_;
    Time wait_;
    std::array<Values, 3> table_;

  public:
    Program(Skill skill, Time wait, std::array<Values, 3> table)
        : skill_(skill), wait_(wait), table_(table) {}
    Skill identity() const noexcept override { return skill_; }
    Choice decide(const Frame& f) noexcept override {
        if (!f.observation || !f.observation->clear) {
            if (f.advice) return std::monostate{};
            return Ask{f.last_request + 1, "check_scene", f.now_ns + wait_};
        }
        if (f.advice) {
            if (f.advice->hint != "recheck") return Finish{};
            return Resume{f.advice->request, f.observation->sample};
        }
        if (f.last_seq >= table_.size()) return Finish{};
        return Propose{f.last_seq + 1, f.observation->sample, f.now_ns + 8, table_[f.last_seq]};
    }
};

template <typename E> void send_event(Resource& r, const Key& key, Time at, const E& event) {
    const auto reply = r.receive({at, E::role, key}, event);
    if (!reply.ok()) {
        std::fprintf(stderr, "event refused (%s)\n", name(reply.code).data());
        std::exit(1);
    }
}

struct Job {
    Resource& r;
    Key key;
    Program local;
    Values observation;
    void sense(Time now, Counter id, bool clear) {
        const auto& p = r.profile();
        send_event(r, key, now, Observe{{p.clock, p.context, now, 0}, id, clear, observation});
    }
    void plan(Time now) { expect(r.step(now, key, local).ok()); }
    void write(Time now) {
        const auto candidate = r.pending();
        expect(candidate.has_value());
        send_event(r, key, now, Commit{candidate->seq});
        send_event(r, key, now, Ack{candidate->seq});
    }
    void conclude(Id goal, Finding measured) {
        send_event(r, key, 30, Finish{});
        // A separate synthetic observation and grade, independent of the command count.
        send_event(r, key, 31, Effect{{"mono", r.profile().context, 31, 0}, 1, true});
        send_event(
            r, key, 31,
            Verify{1, r.profile().skill.criterion, goal, measured, Finding::pass, Finding::pass});
        send_event(r, key, 31, Exit{1});
        const auto s = r.status();
        std::printf("%.*s %s %s\n", static_cast<int>(key.resource.view().size()),
                    key.resource.view().data(), name(s.phase).data(), name(s.outcome).data());
    }
};

void assist(Runtime<2>& runtime, Job& expected, Time now) {
    auto slot = runtime.select<1>(now)[0];
    expect(slot && slot->key == expected.key);
    const auto& h = *slot;
    std::printf("advisor selected %.*s\n", static_cast<int>(h.key.resource.view().size()),
                h.key.resource.view().data());
    send_event(expected.r, h.key, now, Advise{h.request.request, h.context, h.goal, "recheck"});
    expect(!expected.r.pending());
    expected.sense(now + 1, 3, true);
    expected.plan(now + 1); // Review only.
    expect(!expected.r.pending() && expected.r.status().phase == Phase::running);
    expected.plan(now + 2);
    expected.write(now + 3);
}
} // namespace

int main() {
    const Skill dock{"dock", "1", "velocity", "station.1"};
    const Skill pinch{"pinch", "4", "position", "grip.1"};
    const Profile base{"base",
                           "base.1",
                           "mono",
                           "body",
                           "M12",
                           3,
                           6,
                           dock,
                           2,
                           10,
                           {{"forward", "mm_s", -100, 100, 20, 0}}, {{"speed", "mm_s"}}};
    const Profile hand{
        "hand",
        "hand.1",
        "mono",
        "palm",
        "cal.5",
        3,
        6,
        pinch,
        2,
        10,
        {{"index", "mrad", 0, 1800, 100, 0}, {"thumb", "mrad", 0, 1800, 100, 0}},
        {{"a", "mrad"}, {"b", "mrad"}}};
    SimulatedDevice a, b;
    Runtime<2> runtime;
    auto* base_lane = runtime.bind(base, a);
    auto* hand_lane = runtime.bind(hand, b);
    expect(base_lane && hand_lane);
    Job cart{*base_lane, {"base", "T42", 7}, Program{dock, 35, {Values{10}, {20}, {0}}}, {0}};
    Job grip{*hand_lane,
             {"hand", "T21", 7},
             Program{pinch, 18, {Values{30, 40}, {70, 80}, {75, 85}}},
             {0, 0}};
    send_event(cart.r, cart.key, 0, Delegate{"base.1", 3, "M12", dock, "K", 120, {-50}, {50}});
    send_event(grip.r, grip.key, 0,
               Delegate{"hand.1", 3, "cal.5", pinch, "grip", 120, {0, 0}, {500, 500}});

    for (auto* job : {&cart, &grip}) {
        job->sense(1, 1, true);
        job->plan(1);
        job->write(2);
        job->sense(7, 2, false);
        job->plan(7);
        expect(job->r.status().phase == Phase::waiting);
    }
    assist(runtime, grip, 9);
    assist(runtime, cart, 15);
    for (auto* job : {&cart, &grip}) {
        job->sense(22, 4, true);
        job->plan(22);
        job->write(23);
        expect(job->r.status().outcome == Outcome::unknown);
    }
    cart.conclude("K", Finding::pass);
    grip.conclude("grip", Finding::unknown);
    expect(a.writes == 3 && b.writes == 3);
    expect(cart.r.status().outcome == Outcome::success);
    expect(grip.r.status().outcome == Outcome::unknown);
}

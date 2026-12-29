#include <weftlark/runtime.hpp>

using namespace weftlark;
struct Device final : Platform {
    // Stack-only test double. Fail loudly if a path tries to delete it.
    static void operator delete(void*) noexcept { __builtin_trap(); }
    unsigned writes{}, stops{};
    bool try_write(const Write&) noexcept override {
        ++writes;
        return true;
    }
    void on_barrier(const Key&, Time, Phase, Cause) noexcept override { ++stops; }
};

extern "C" int probe(int revoke_first) {
    constexpr Skill skill{"dock", "1", "velocity", "station.1"};
    constexpr Profile p{"base",
                        "base.1",
                        "mono",
                        "body",
                        "M12",
                        3,
                        6,
                        skill,
                        2,
                        10,
                        {{"forward", "mm_s", -100, 100, 20, 0}}};
    constexpr Key key{"base", "T1", 7};
    Device d;
    Runtime<1> runtime;
    auto* lane = runtime.bind(p, d);
    if (!lane) return -1;
    auto send = [&](Time t, auto event) { return lane->receive({t, event.role, key}, event); };
    if (!send(0, Delegate{"base.1", 3, "M12", skill, "K", 120, {-50}, {50}}).ok()) return -2;
    if (!send(1, Observe{{"mono", "M12", 1, 0}, 1, true, {0}}).ok()) return -3;
    if (!send(2, Propose{1, 1, 10, {10}}).ok()) return -4;
    if (revoke_first && !send(3, Revoke{}).ok()) return -5;
    auto result = send(3, Commit{1});
    if (revoke_first) {
        if (result.code != Code::wrong_phase || d.stops != 1 || d.writes) return -6;
        return 0;
    }
    if (!result.ok() || d.writes != 1 || d.stops) return -7;
    if (!send(4, Ack{1}).ok() || !send(5, Revoke{}).ok() || d.stops != 1) return -8;
    return 1;
}

#include <weftlark/runtime.hpp>
#include <weftlark/scope.hpp>

#include <cstdio>
#include <cstdlib>
#include <new>
#include <type_traits>

using namespace weftlark;
static_assert(protocol_version == WEFTLARK_EXPECT_VERSION);
static_assert(!std::is_copy_constructible_v<Resource>);
static_assert(!std::is_move_constructible_v<Runtime<2>>);
static_assert(std::is_nothrow_move_constructible_v<Event>);

// In this test executable only, detect a regression to ordinary heap allocation on the path.
static std::size_t allocations{};
void* operator new(std::size_t n) {
    ++allocations;
    if (auto* p = std::malloc(n ? n : 1)) return p;
    std::abort();
}
void operator delete(void* p) noexcept {
    std::free(p);
}
void operator delete(void* p, std::size_t) noexcept {
    std::free(p);
}
void* operator new[](std::size_t n) {
    return ::operator new(n);
}
void operator delete[](void* p) noexcept {
    ::operator delete(p);
}
void operator delete[](void* p, std::size_t) noexcept {
    ::operator delete(p);
}

#define CHECK(e)                                                                                   \
    do {                                                                                           \
        if (!(e)) {                                                                                \
            std::fprintf(stderr, "%s:%d check failed: %s\n", __FILE__, __LINE__, #e);              \
            std::abort();                                                                          \
        }                                                                                          \
    } while (false)

namespace {
const Skill dock{"dock", "1", "velocity", "station.1"};
const Key k{"base", "T", 7};
const Profile profile{
    "base", "base.1", "local", "body", "M12", 3, 6, dock, 2, 10, {{"v", "mm_s", -100, 100, 20, 0}}, {{"speed", "mm_s"}}};
const Delegate grant{"base.1", 3, "M12", dock, "K", 120, {-50}, {50}};
const Observe obs{{"local", "M12", 1, 0}, 1, true, {0}};
const Propose proposal{1, 1, 10, {10}};

struct Device final : Platform {
    unsigned calls{}, writes{}, barriers{};
    Write last{};
    bool allow{true};
    Resource* reenter{};
    Code nested{Code::ok};
    bool try_write(const Write& w) noexcept override {
        ++calls;
        if (reenter)
            nested = reenter->receive({w.starts_ns, Role::writer, w.key}, Commit{w.seq}).code;
        if (!allow) return false;
        last = w;
        ++writes;
        return true;
    }
    void on_barrier(const Key&, Time, Phase phase, Cause) noexcept override {
        CHECK(phase == Phase::waiting || phase == Phase::retiring);
        ++barriers;
    }
};

struct Journal final : Audit {
    unsigned count{}, rejected{}, commits{}, acks{};
    void record(const Input& in, const Event& e, const Result& r) noexcept override {
        ++count;
        if (!r.ok()) ++rejected;
        if (r.write) {
            CHECK(r.ok() && std::holds_alternative<Commit>(e));
            CHECK(r.write->key == in.key && r.write->starts_ns == in.at_ns);
            ++commits;
        }
        if (r.ok() && std::holds_alternative<Ack>(e)) ++acks;
    }
};

struct Fixture {
    Device device;
    Journal journal;
    Runtime<1> runtime;
    Resource* r = runtime.bind(profile, device, &journal);
    template <typename E> Result send(Time now, const E& event, Key key = k) {
        return r->receive({now, E::role, key}, event);
    }
    void ready() {
        CHECK(send(0, grant).ok());
        CHECK(send(1, obs).ok());
        CHECK(send(2, proposal).ok());
        CHECK(r->pending()->seq == 1);
    }
};

void registration() {
    Device device;
    Runtime<2> registry;
    auto p = profile;
    p.axes[0].unit = {};
    CHECK(!registry.bind(p, device));
    p = profile;
    p.axes.append(p.axes[0]);
    CHECK(!registry.bind(p, device));
    auto* base = registry.bind(profile, device);
    CHECK(base && registry.find("base") == base);
    CHECK(!registry.bind(profile, device));
    p = profile;
    p.resource = "hand";
    p.clock = "unsynchronised";
    CHECK(!registry.bind(p, device));
    p.clock = profile.clock;
    CHECK(registry.bind(p, device));
    p.resource = "spare";
    CHECK(!registry.bind(p, device));
    CHECK(!registry.find("spare"));
    CHECK(!Id{"a b"}.valid());
    CHECK(Id{"too_long_012345678901234567890123456"}.valid());
    CHECK(!Id{"hidden\0suffix"}.valid());
    CHECK(!Profile{}.valid());
}

void scope_checks() {
    // No physical adapter is created. Check both directions with otherwise identical IDs.
    const Scope physical{"physical", "r1"};
    const Scope simulation{"simulation", "r1"};
    const Origin reading{"simulation", "r1", "measurement"};
    CHECK(physical.check(reading, obs) == "wrong_world");
    CHECK(physical.check({"simulation", "r1", "assessment"}, Verify{}) == "wrong_world");
    CHECK(physical.check({"simulation", "r1", "receipt"}, Ack{}) == "wrong_world");
    CHECK(simulation.check(reading, obs).empty());
    CHECK(simulation.check({"physical", "r1", "receipt"}, Ack{}) == "wrong_world");
    CHECK(simulation.check({"simulation", "r2", "local"}, Commit{}) == "wrong_run");
    CHECK(simulation.check({"simulation", "r1", "truth"}, obs) == "wrong_source");
    CHECK(simulation.check({"simulation", "r1", "forecast"}, Advise{}).empty());
    CHECK(simulation.check({"simulation", "r1", "forecast"}, Commit{}) == "wrong_source");
}

void final_writer() {
    Fixture f;
    f.device.reenter = f.r;
    f.ready();
    CHECK(f.device.calls == 0);
    CHECK(f.r->receive({3, Role::advisor, k}, Commit{1}).code == Code::wrong_role);
    CHECK(f.device.calls == 0);
    auto result = f.send(3, Commit{1});
    CHECK(result.ok() && result.write && result.write->values == proposal.values);
    CHECK(f.device.nested == Code::busy);
    CHECK(f.device.writes == 1 && f.device.calls == 1);
    CHECK(!f.r->pending());
    CHECK(f.send(3, Commit{1}).code == Code::no_candidate);
    CHECK(f.send(4, Ack{1}).status.outcome == Outcome::unknown);
    CHECK(f.journal.count == 7 && f.journal.rejected == 2);
    CHECK(f.journal.commits == 1 && f.journal.acks == 1);
}

void refused_device_write() {
    Fixture f;
    f.ready();
    f.device.allow = false;
    auto failed = f.send(3, Commit{1});
    CHECK(!failed.ok() && !failed.write && failed.code == Code::write_failed);
    CHECK(failed.status.phase == Phase::retiring && failed.status.cause == Cause::write_failed);
    CHECK(f.device.barriers == 1 && f.device.calls == 1 && f.device.writes == 0);
    CHECK(f.send(3, Commit{1}).code == Code::wrong_phase);
    CHECK(!f.r->pending() && f.journal.commits == 0);
    CHECK(f.send(4, Effect{{"local", "M12", 4, 0}, 1, true}).ok());
    CHECK(f.send(4, Exit{1}).ok());
    Key renewed{"base", "T2", 8};
    CHECK(f.send(5, grant, renewed).ok());
    CHECK(f.send(6, Observe{{"local", "M12", 6, 0}, 1, true, {0}}, renewed).ok());
    // The rejected +10 proposal must not prevent the full permitted -20 step.
    CHECK(f.send(6, Propose{1, 1, 20, {-20}}, renewed).ok());
}

void guards() {
    Fixture f;
    CHECK(f.r->receive({0, {}, k}, grant).code == Code::wrong_role);
    CHECK(f.send(1, grant).ok());
    CHECK(f.send(max_time + 1, obs).code == Code::invalid_event);
    auto bad = obs;
    bad.stamp.sampled_ns = 0;
    bad.stamp.error_ns = max_time;
    CHECK(f.send(1, bad).code == Code::unavailable_sample);
    CHECK(f.send(1, obs).ok());
    Values over;
    for (std::size_t i = 0; i < 52; ++i)
        CHECK(over.append(1));
    CHECK(over.valid() && over.size() == 52);
    CHECK(f.send(2, Propose{1, 1, 9, over}).code == Code::axis_count);
    CHECK(f.send(2, Propose{0, 1, 9, {1}}).code == Code::invalid_event);
    CHECK(f.send(2, proposal).ok());
    CHECK(f.send(3, Revoke{}).ok());
    CHECK(f.device.barriers == 1 && !f.r->pending() && !f.r->deadline());
    CHECK(f.send(3, Commit{1}).code == Code::wrong_phase);
    CHECK(f.send(3, Ack{0}).ok());
    CHECK(f.r->status().phase == Phase::retiring);
    CHECK(f.device.calls == 0);
}

struct StoredSkill final : LocalSkill {
    Skill id = dock;
    unsigned calls{};
    Skill identity() const noexcept override { return id; }
    Choice decide(const Frame& frame) noexcept override {
        ++calls;
        if (!frame.observation || !frame.observation->clear)
            return Ask{frame.last_request + 1, "uncertain", 80};
        if (frame.advice) return Resume{frame.advice->request, frame.observation->sample};
        return Propose{frame.last_seq + 1, frame.observation->sample, 100, {10}};
    }
};

void provider() {
    Fixture f;
    StoredSkill local;
    CHECK(f.send(0, grant).ok());
    local.id.revision = "other";
    CHECK(f.r->step(0, k, local).code == Code::unsupported && local.calls == 0);
    local.id = dock;
    CHECK(f.send(1, obs).ok());
    CHECK(f.r->step(1, k, local).ok());
    CHECK(f.r->pending() && f.device.writes == 0);
    CHECK(f.send(2, Commit{1}).ok());
    CHECK(f.r->step(11, k, local).status.phase == Phase::waiting);
    CHECK(f.r->help() && f.r->deadline() == 80);
    CHECK(f.send(12, Advise{1, "M12", "K", "fix"}).ok());
    CHECK(!f.r->help() && f.r->deadline() == 80);
    CHECK(f.send(13, Observe{{"local", "M12", 13, 0}, 2, true, {10}}).ok());
    CHECK(f.r->step(13, k, local).status.phase == Phase::running);
    CHECK(!f.r->pending() && f.r->deadline() == 120);
    CHECK(f.r->step(14, k, local).ok() && f.r->pending()->seq == 2);
    CHECK(f.send(14, Revoke{}).ok());
    CHECK(f.send(15, Effect{{"local", "M12", 15, 0}, 1, true}).ok());
    CHECK(f.send(15, Exit{1}).ok());
    Key next{"base", "B", 8};
    CHECK(f.send(16, grant, next).ok());
    CHECK(f.r->step(16, k, local).code == Code::wrong_generation);
    CHECK(local.calls == 4 && !f.r->pending() && f.device.writes == 1);
    CHECK(f.send(17, Observe{{"local", "M12", 17, 0}, 1, true, {10}}, next).ok());
    CHECK(f.r->step(17, next, local).ok() && local.calls == 5);
    CHECK(f.send(18, Commit{1}, next).ok() && f.device.writes == 2);
}

void attention() {
    Runtime<3> runtime;
    Device device;
    for (Id id : {Id{"arm"}, Id{"base"}, Id{"hand"}}) {
        auto p = profile;
        p.resource = id;
        auto* lane = runtime.bind(p, device);
        Key key{id, "task", 7};
        CHECK(lane->receive({1, Role::issuer, key}, grant).ok());
        Time due = id == "arm" ? 70 : 40;
        CHECK(lane->receive({2, Role::provider, key}, Ask{1, "inspect", due}).ok());
    }
    CHECK(runtime.select<1>(3)[0]->key.resource == "base");
    auto batch = runtime.select<2>(4);
    CHECK(batch[0]->key.resource == "base" && batch[1]->key.resource == "hand");
    auto prefer_arm = [](const Help& a, const Help& b) noexcept {
        return a.key.resource == "arm" && b.key.resource != "arm";
    };
    CHECK(runtime.select<1>(5, prefer_arm)[0]->key.resource == "arm");
    auto after = runtime.select<3>(40);
    CHECK(after[0]->key.resource == "arm" && !after[1] && !after[2]);
    CHECK(!runtime.select<1>(70)[0]);
    CHECK(device.barriers == 6 && device.calls == 0);
}

void attention_ties_after_displacement() {
    Runtime<3> runtime;
    Device device;
    for (Id id : {Id{"arm"}, Id{"base"}, Id{"hand"}}) {
        auto p = profile;
        p.resource = id;
        auto* lane = runtime.bind(p, device);
        Key key{id, "task", 7};
        CHECK(lane && lane->receive({1, Role::issuer, key}, grant).ok());
        Time due = id == "hand" ? 30 : 40;
        CHECK(lane->receive({2, Role::provider, key}, Ask{1, "inspect", due}).ok());
    }
    const auto pair = runtime.select<2>(3);
    CHECK(pair[0] && pair[0]->key.resource == "hand");
    CHECK(pair[1] && pair[1]->key.resource == "arm");
}

void full_width_loop() {
    Profile p = profile;
    Delegate g = grant;
    Observe o = obs;
    Propose a = proposal;
    char text[] = "q00";
    for (int i = 1; i < 32; ++i) {
        text[1] = static_cast<char>('0' + i / 10);
        text[2] = static_cast<char>('0' + i % 10);
        CHECK(p.inputs.append({Id{text}, "mrad"}));
        CHECK(p.axes.append({Id{text}, "mrad", -100, 100, 20, 0}));
        CHECK(g.lower.append(-20) && g.upper.append(20));
        CHECK(o.values.append(0) && a.values.append(10));
    }
    g.deadline_ns = 100000;
    a.expires_ns = 90000;
    Runtime<1> rt;
    Device device;
    Resource* r = rt.bind(p, device);
    CHECK(r && r->receive({0, Role::issuer, k}, g).ok());
    const auto before = allocations;
    for (Counter i = 1; i <= 10000; ++i) {
        Time now = Time{i} * 3;
        o.stamp.sampled_ns = now;
        o.sample = a.sample = a.seq = i;
        CHECK(r->receive({now, Role::observer, k}, o).ok());
        CHECK(r->receive({now, Role::provider, k}, a).ok());
        CHECK(r->receive({now, Role::writer, k}, Commit{i}).ok());
    }
    CHECK(allocations == before);
    CHECK(device.writes == 10000 && device.last.values[31] == 10);
}
} // namespace

int main() {
    registration();
    scope_checks();
    final_writer();
    refused_device_write();
    guards();
    provider();
    attention();
    attention_ties_after_displacement();
    full_width_loop();
    std::puts("native checks passed (10,000 full-width iterations without ordinary operator new)");
}

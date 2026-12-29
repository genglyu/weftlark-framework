#pragma once

#include <weftlark/types.hpp>

namespace weftlark {

// Synchronous, bounded callbacks. A rejected write must leave the device untouched.
// Waiting and retiring require an explicit domain-specific response from the platform.
class Platform {
  public:
    virtual ~Platform() = default;
    virtual bool try_write(const Write&) noexcept = 0;
    virtual void on_barrier(const Key&, Time, Phase, Cause) noexcept = 0;
};

// Optional, synchronous observation point. Copy to a bounded queue before slow I/O.
class Audit {
  public:
    virtual ~Audit() = default;
    virtual void record(const Input&, const Event&, const Result&) noexcept = 0;
};

struct Frame {
    const Profile& profile;
    const Key& key;
    const Delegate& grant;
    const Values& previous; // Last committed setpoint, including across generations.
    Time now_ns;
    Counter last_seq, last_request;
    const Observe* observation; // Null when absent or stale. Check clear before using it.
    const Advise* advice;       // Available only during review.
};

using Choice = std::variant<std::monostate, Propose, Ask, Resume, Finish>;

class LocalSkill {
  public:
    virtual ~LocalSkill() = default;
    virtual Skill identity() const noexcept = 0;
    virtual Choice decide(const Frame&) noexcept = 0;
};

struct Help {
    Key key;
    Id context, goal;
    Ask request;
};

// One strand (serialized event loop) owns a resource. All sessions share this same gate.
class Resource final {
  public:
    Resource(const Resource&) = delete;
    Resource& operator=(const Resource&) = delete;
    const Profile& profile() const noexcept { return profile_; }
    Key key() const noexcept { return key_; }
    Status status() const noexcept { return status_; }
    std::optional<Propose> pending() const noexcept { return pending_; }
    std::optional<Help> help() const noexcept;
    std::optional<Time> deadline() const noexcept;
    [[nodiscard]] Result receive(const Input&, const Event&) noexcept;
    [[nodiscard]] Result tick(Time now) noexcept;
    // Calls the installed provider. Only receive(..., Commit{seq}) may reach try_write.
    [[nodiscard]] Result step(Time now, const Key&, LocalSkill&) noexcept;

  private:
    template <std::size_t> friend class Runtime;
    Resource() noexcept = default;
    void bind(const Profile&, Platform&, Audit*) noexcept;
    bool live() const noexcept;
    void retire(Cause) noexcept;
    Code advance(Time) noexcept;
    Code use(const Delegate&, const Key&) noexcept;
    Code use(const Tick&) noexcept { return Code::ok; }
    Code use(const Veto&) noexcept;
    Code use(const Reconnect&) noexcept;
    Code use(const Context&) noexcept;
    Code use(const Observe&) noexcept;
    Code use(const Ask&) noexcept;
    Code use(const Advise&) noexcept;
    Code use(const Resume&) noexcept;
    Code use(const Propose&) noexcept;
    Code use(const Commit&, std::optional<Write>&) noexcept;
    Code use(const Ack&) noexcept;
    Code use(const Finish&) noexcept;
    Code use(const Revoke&) noexcept;
    Code use(const Effect&) noexcept;
    Code use(const Violation&) noexcept;
    Code use(const Verify&) noexcept;
    Code use(const Exit&) noexcept;
    Code measurement(const Measurement&) const noexcept;
    Code sample(Counter, Time) const noexcept;
    Code candidate(const Propose&) const noexcept;
    Code evidence(Counter, bool final) const noexcept;
    Profile profile_;
    Platform* platform_{};
    Audit* audit_{};
    Status status_;
    Key key_;
    Delegate grant_;
    Values previous_;
    Time now_{}, start_{}, barrier_{}, last_end_{}, advised_at_{};
    Counter proposed_{}, dispatched_{}, verified_{}, proof_at_barrier_{};
    bool handling_{}, vetoed_{}, conclusive_{};
    std::optional<Observe> observation_;
    std::optional<Propose> pending_;
    Ask question_;
    Advise advice_;
    std::optional<Effect> effect_;
};

struct EarliestDeadline {
    bool operator()(const Help& a, const Help& b) const noexcept {
        return a.request.until_ns < b.request.until_ns;
    }
};

// Registration costs are bounded by Capacity. Keep the returned pointer for direct hot-path use.
// There is no second ownership table per skill, session, or generation.
template <std::size_t Capacity> class Runtime final {
    static_assert(Capacity > 0);
    Resource resources_[Capacity];
    std::size_t size_{};

  public:
    Resource* find(Id id) noexcept {
        for (std::size_t i = 0; i < size_; ++i)
            if (resources_[i].profile().resource == id) return &resources_[i];
        return nullptr;
    }
    [[nodiscard]] Resource* bind(const Profile& profile, Platform& platform,
                                 Audit* audit = nullptr) noexcept {
        if (size_ == Capacity || !profile.valid() || find(profile.resource)) return nullptr;
        // select() advances the whole registry with one clock and compares absolute deadlines.
        if (size_ && profile.clock != resources_[0].profile().clock) return nullptr;
        auto& r = resources_[size_++];
        r.bind(profile, platform, audit);
        return &r;
    }

    // Return one request per attention slot, with registration order breaking ties.
    // An answer still has to pass receive and the local provider must explicitly resume.
    template <std::size_t Slots, typename Earlier = EarliestDeadline>
    std::array<std::optional<Help>, Slots> select(Time now, Earlier earlier = {}) noexcept {
        static_assert(Slots > 0);
        std::array<std::optional<Help>, Slots> queue{};
        for (std::size_t i = 0; i < size_; ++i) {
            Resource& r = resources_[i];
            if (!r.tick(now).ok()) continue;
            auto next = r.help();
            if (!next) continue;
            for (std::size_t pos = 0; pos < Slots; ++pos) {
                if (queue[pos] && !earlier(*next, *queue[pos])) continue;
                // Shift the suffix together so displaced ties retain registration order.
                for (std::size_t j = Slots - 1; j > pos; --j)
                    queue[j] = queue[j - 1];
                queue[pos] = next;
                break;
            }
        }
        return queue;
    }
};
} // namespace weftlark

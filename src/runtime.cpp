#include <weftlark/runtime.hpp>

#include <type_traits>
#include <utility>

namespace weftlark {
namespace {

template <typename T>
constexpr bool resource_only = std::is_same_v<T, Tick> || std::is_same_v<T, Veto> ||
                               std::is_same_v<T, Reconnect> || std::is_same_v<T, Context>;

bool valid(const Measurement& m) noexcept {
    return m.context.valid() && m.clock.valid() && m.sampled_ns <= max_time &&
           m.error_ns <= max_time;
}

bool valid(Finding f) noexcept {
    return f == Finding::pass || f == Finding::fail || f == Finding::unknown;
}

bool valid(const Tick&) noexcept {
    return true;
}
bool valid(const Veto&) noexcept {
    return true;
}
bool valid(const Reconnect& e) noexcept {
    return e.epoch != 0;
}
bool valid(const Context& e) noexcept {
    return e.context.valid();
}
bool valid(const Delegate& e) noexcept {
    return e.profile.valid() && e.epoch && e.context.valid() && e.goal.valid() && e.skill.valid() &&
           e.deadline_ns <= max_time && e.lower.valid() && e.upper.valid();
}
bool valid(const Observe& e) noexcept {
    return valid(e.stamp) && e.sample && e.values.valid();
}
bool valid(const Ask& e) noexcept {
    return e.request && e.reason.valid() && e.until_ns <= max_time;
}
bool valid(const Advise& e) noexcept {
    return e.request && e.context.valid() && e.goal.valid() && e.hint.valid();
}
bool valid(const Resume& e) noexcept {
    return e.request && e.sample;
}
bool valid(const Propose& e) noexcept {
    return e.seq && e.sample && e.expires_ns <= max_time && e.values.valid();
}
bool valid(const Commit& e) noexcept {
    return e.seq != 0;
}
bool valid(const Ack&) noexcept {
    return true;
}
bool valid(const Finish&) noexcept {
    return true;
}
bool valid(const Revoke&) noexcept {
    return true;
}
bool valid(const Effect& e) noexcept {
    return valid(e.stamp) && e.proof;
}
bool valid(const Violation& e) noexcept {
    return e.proof != 0;
}
bool valid(const Verify& e) noexcept {
    return e.proof && e.criterion.valid() && e.goal.valid() && valid(e.target) &&
           valid(e.constraints) && valid(e.history);
}
bool valid(const Exit& e) noexcept {
    return e.proof != 0;
}
} // namespace

void Resource::bind(const Profile& profile, Platform& platform, Audit* audit) noexcept {
    profile_ = profile;
    platform_ = &platform;
    audit_ = audit;
    key_.resource = profile.resource;
    for (std::size_t i = 0; i < profile.axes.size(); ++i)
        previous_.append(profile.axes[i].initial);
}

bool Resource::live() const noexcept {
    return status_.phase == Phase::running || status_.phase == Phase::waiting ||
           status_.phase == Phase::review;
}

std::optional<Help> Resource::help() const noexcept {
    if (status_.phase != Phase::waiting) return {};
    return Help{key_, profile_.context, grant_.goal, question_};
}

std::optional<Time> Resource::deadline() const noexcept {
    if (!live()) return {};
    return status_.phase == Phase::running ? grant_.deadline_ns : question_.until_ns;
}

void Resource::retire(Cause cause) noexcept {
    if (live()) {
        status_.phase = Phase::retiring;
        status_.cause = cause;
        pending_.reset();
    }
    if (status_.phase == Phase::retiring) {
        barrier_ = now_;
        proof_at_barrier_ = effect_ ? effect_->proof : 0;
        platform_->on_barrier(key_, now_, Phase::retiring, cause);
    }
}

Code Resource::advance(Time t) noexcept {
    if (t < now_) return Code::clock_regression;
    now_ = t;
    if (const auto end = deadline(); end && now_ >= *end)
        retire(status_.phase == Phase::running ? Cause::expired : Cause::help_expired);
    return Code::ok;
}

Result Resource::receive(const Input& in, const Event& event) noexcept {
    if (handling_) return {Code::busy, status_, {}};
    handling_ = true;
    std::optional<Write> write;
    const Code code = std::visit(
        [&]<typename T>(const T& e) noexcept -> Code {
            if (!in.key.resource.valid() || in.at_ns > max_time || !valid(e))
                return Code::invalid_event;
            if constexpr (!resource_only<T>) {
                if (in.key.generation == 0 || !in.key.task.valid()) return Code::invalid_event;
            }
            if (in.key.resource != profile_.resource) return Code::wrong_resource;
            if (const auto rc = advance(in.at_ns); rc != Code::ok) return rc;
            if (in.by != T::role) return Code::wrong_role;
            if constexpr (std::is_same_v<T, Delegate>) {
                return use(e, in.key);
            } else {
                if constexpr (!resource_only<T>) {
                    if (in.key.generation != key_.generation) return Code::wrong_generation;
                    if (in.key.task != key_.task) return Code::wrong_task;
                }
                if constexpr (std::is_same_v<T, Commit>)
                    return use(e, write);
                else
                    return use(e);
            }
        },
        event);
    const Result result{code, status_, write};
    if (audit_) audit_->record(in, event, result);
    handling_ = false;
    return result;
}

Result Resource::tick(Time now) noexcept {
    return receive({now, Role::platform, {profile_.resource, {}, 0}}, Tick{});
}

Result Resource::step(Time now, const Key& key, LocalSkill& skill) noexcept {
    auto result = tick(now);
    if (!result.ok()) return result;
    if (key.resource != key_.resource) return {Code::wrong_resource, status_, {}};
    if (key.generation != key_.generation) return {Code::wrong_generation, status_, {}};
    if (key.task != key_.task) return {Code::wrong_task, status_, {}};
    if (status_.phase != Phase::running && status_.phase != Phase::review)
        return {Code::wrong_phase, status_, {}};
    handling_ = true;
    if (skill.identity() != profile_.skill) {
        handling_ = false;
        return {Code::unsupported, status_, {}};
    }
    const auto* obs = observation_ && now_ < observation_->stamp.earliest() + profile_.ttl_ns
                          ? &*observation_
                          : nullptr;
    const auto* hint = status_.phase == Phase::review ? &advice_ : nullptr;
    const Choice choice = skill.decide(
        {profile_, key_, grant_, previous_, now_, proposed_, question_.request, obs, hint});
    handling_ = false;
    return std::visit(
        [&]<typename T>(const T& e) noexcept -> Result {
            if constexpr (std::is_same_v<T, std::monostate>)
                return result;
            else
                return receive({now, Role::provider, key_}, e);
        },
        choice);
}

Code Resource::use(const Veto& e) noexcept {
    vetoed_ = e.active;
    if (vetoed_) retire(Cause::vetoed);
    return Code::ok;
}

Code Resource::use(const Reconnect& e) noexcept {
    if (e.epoch <= profile_.epoch) return Code::wrong_epoch;
    profile_.epoch = e.epoch;
    retire(Cause::reconnected);
    return Code::ok;
}

Code Resource::use(const Context& e) noexcept {
    if (e.context != profile_.context) {
        profile_.context = e.context;
        retire(Cause::context_changed);
    }
    return Code::ok;
}

Code Resource::use(const Delegate& e, const Key& key) noexcept {
    if (status_.phase != Phase::idle && status_.phase != Phase::closed) return Code::busy;
    if (vetoed_) return Code::vetoed;
    if (e.epoch != profile_.epoch) return Code::wrong_epoch;
    if (key.generation <= std::max(profile_.floor, key_.generation)) return Code::wrong_generation;
    if (e.profile != profile_.profile || e.skill != profile_.skill) return Code::unsupported;
    if (e.context != profile_.context) return Code::wrong_context;
    if (now_ + profile_.tick_ns >= e.deadline_ns) return Code::invalid_window;
    if (e.lower.size() != previous_.size() || e.upper.size() != previous_.size())
        return Code::axis_count;
    for (std::size_t i = 0; i < previous_.size(); ++i) {
        if (e.lower[i] < profile_.axes[i].min || e.lower[i] > e.upper[i] ||
            e.upper[i] > profile_.axes[i].max)
            return Code::out_of_scope;
    }

    key_ = key;
    grant_ = e;
    status_ = {key.generation, Phase::running, Cause::none, Outcome::unknown};
    start_ = now_;
    barrier_ = last_end_ = advised_at_ = 0;
    proposed_ = dispatched_ = verified_ = proof_at_barrier_ = 0;
    conclusive_ = false;
    observation_.reset();
    pending_.reset();
    question_ = {};
    advice_ = {};
    effect_.reset();
    return Code::ok;
}

Code Resource::measurement(const Measurement& stamp) const noexcept {
    if (stamp.context != profile_.context) return Code::wrong_context;
    if (stamp.clock != profile_.clock) return Code::untrusted_time;
    if (stamp.sampled_ns < stamp.error_ns || stamp.earliest() < start_ ||
        stamp.sampled_ns + stamp.error_ns > now_)
        return Code::unavailable_sample;
    return Code::ok;
}

Code Resource::use(const Observe& e) noexcept {
    if (!live()) return Code::wrong_phase;
    if (e.values.size() != previous_.size()) return Code::axis_count;
    if (auto rc = measurement(e.stamp); rc != Code::ok) return rc;
    if (observation_ &&
        (e.sample <= observation_->sample || e.stamp.sampled_ns <= observation_->stamp.sampled_ns))
        return Code::sample_order;
    observation_ = e;
    pending_.reset();
    return Code::ok;
}

Code Resource::sample(Counter id, Time end) const noexcept {
    if (!observation_ || observation_->sample != id) return Code::missing_sample;
    if (end >= observation_->stamp.earliest() + profile_.ttl_ns) return Code::stale_sample;
    if (!observation_->clear) return Code::blocked;
    return Code::ok;
}

Code Resource::use(const Ask& e) noexcept {
    if (status_.phase != Phase::running) return Code::wrong_phase;
    if (e.request <= question_.request) return Code::request_order;
    if (now_ >= e.until_ns || e.until_ns > grant_.deadline_ns) return Code::invalid_window;
    question_ = e;
    status_.phase = Phase::waiting;
    pending_.reset();
    platform_->on_barrier(key_, now_, Phase::waiting, Cause::none);
    return Code::ok;
}

Code Resource::use(const Advise& e) noexcept {
    if (status_.phase != Phase::waiting) return Code::wrong_phase;
    if (question_.request != e.request) return Code::wrong_request;
    if (e.context != profile_.context) return Code::wrong_context;
    if (e.goal != grant_.goal) return Code::wrong_goal;
    advice_ = e;
    advised_at_ = now_;
    status_.phase = Phase::review;
    return Code::ok;
}

Code Resource::use(const Resume& e) noexcept {
    if (status_.phase != Phase::review) return Code::wrong_phase;
    if (e.request != question_.request) return Code::wrong_request;
    if (auto rc = sample(e.sample, now_); rc != Code::ok) return rc;
    if (observation_->stamp.earliest() <= advised_at_) return Code::reobserve;
    status_.phase = Phase::running;
    return Code::ok;
}

Code Resource::candidate(const Propose& e) const noexcept {
    const Time end = now_ + profile_.tick_ns;
    if (end >= e.expires_ns || e.expires_ns > grant_.deadline_ns) return Code::invalid_window;
    if (auto rc = sample(e.sample, end); rc != Code::ok) return rc;
    if (e.values.size() != previous_.size()) return Code::axis_count;
    for (std::size_t i = 0; i < e.values.size(); ++i) {
        if (e.values[i] < grant_.lower[i] || e.values[i] > grant_.upper[i])
            return Code::out_of_scope;
        const auto delta = std::int64_t{e.values[i]} - previous_[i];
        const auto step = profile_.axes[i].max_step;
        if (delta < -step || delta > step) return Code::step_limit;
    }
    return Code::ok;
}

Code Resource::use(const Propose& e) noexcept {
    if (status_.phase != Phase::running) return Code::wrong_phase;
    if (e.seq <= proposed_) return Code::sequence_order;
    if (auto rc = candidate(e); rc != Code::ok) return rc;
    proposed_ = e.seq;
    pending_ = e;
    return Code::ok;
}

Code Resource::use(const Commit& e, std::optional<Write>& write) noexcept {
    if (status_.phase != Phase::running) return Code::wrong_phase;
    if (!pending_ || pending_->seq != e.seq) return Code::no_candidate;
    if (now_ < last_end_) return Code::overlap;
    if (auto rc = candidate(*pending_); rc != Code::ok) return rc;
    const Write command{key_, e.seq, now_, now_ + profile_.tick_ns, pending_->values};
    pending_.reset();
    if (!platform_->try_write(command)) {
        retire(Cause::write_failed);
        return Code::write_failed;
    }
    dispatched_ = command.seq;
    previous_ = command.values;
    last_end_ = command.ends_ns;
    write = command;
    return Code::ok;
}

Code Resource::use(const Ack& e) noexcept {
    if (e.seq == 0) return status_.phase == Phase::retiring ? Code::ok : Code::wrong_phase;
    return e.seq == dispatched_ ? Code::ok : Code::no_dispatch;
}

Code Resource::use(const Finish&) noexcept {
    if (!live()) return Code::wrong_phase;
    retire(Cause::finished);
    return Code::ok;
}

Code Resource::use(const Revoke&) noexcept {
    if (!live()) return Code::wrong_phase;
    retire(Cause::revoked);
    return Code::ok;
}

Code Resource::use(const Effect& e) noexcept {
    if (auto rc = measurement(e.stamp); rc != Code::ok) return rc;
    if (effect_ && (e.proof <= effect_->proof || e.stamp.sampled_ns <= effect_->stamp.sampled_ns))
        return Code::proof_order;
    effect_ = e;
    return Code::ok;
}

Code Resource::evidence(Counter proof, bool final) const noexcept {
    if (!effect_ || effect_->proof != proof) return Code::missing_proof;
    if (effect_->stamp.context != profile_.context) return Code::wrong_context;
    const Time earliest = effect_->stamp.earliest();
    if (now_ >= earliest + profile_.ttl_ns) return Code::stale_proof;
    if (final && (proof <= proof_at_barrier_ || earliest < std::max(barrier_, last_end_)))
        return Code::early_proof;
    return Code::ok;
}

Code Resource::use(const Violation& e) noexcept {
    if (auto rc = evidence(e.proof, false); rc != Code::ok) return rc;
    status_.outcome = Outcome::failure;
    return Code::ok;
}

Code Resource::use(const Verify& e) noexcept {
    if (status_.cause != Cause::finished) return Code::wrong_phase;
    if (grant_.epoch != profile_.epoch) return Code::wrong_epoch;
    if (grant_.context != profile_.context) return Code::wrong_context;
    if (e.criterion != profile_.skill.criterion) return Code::unsupported;
    if (e.goal != grant_.goal) return Code::wrong_goal;
    if (!dispatched_) return Code::no_dispatch;
    if (auto rc = evidence(e.proof, true); rc != Code::ok) return rc;
    if (conclusive_ || verified_ == e.proof) return Code::already_verified;
    verified_ = e.proof;
    if (e.target == Finding::fail || e.constraints == Finding::fail || e.history == Finding::fail) {
        status_.outcome = Outcome::failure;
        conclusive_ = true;
    } else if (e.target == Finding::pass && e.constraints == Finding::pass &&
               e.history == Finding::pass) {
        if (status_.outcome != Outcome::failure) status_.outcome = Outcome::success;
        conclusive_ = true;
    }
    return Code::ok;
}

Code Resource::use(const Exit& e) noexcept {
    if (status_.phase != Phase::retiring) return Code::wrong_phase;
    if (auto rc = evidence(e.proof, true); rc != Code::ok) return rc;
    if (!effect_->exited) return Code::not_exited;
    status_.phase = Phase::closed;
    return Code::ok;
}
} // namespace weftlark

#pragma once
#include "lab.hpp"

namespace lab {
struct Follow final : LocalSkill {
    Skill identity() const noexcept override { return {"dock", "1", "velocity", "station.1"}; }
    Choice decide(const Frame& f) noexcept override {
        if (!f.observation || !f.observation->clear) return Ask{1, "lost", 80};
        if (f.advice) return Resume{f.advice->request, f.observation->sample};
        return Propose{f.last_seq + 1, f.observation->sample, 90, {10}};
    }
};
} // namespace lab

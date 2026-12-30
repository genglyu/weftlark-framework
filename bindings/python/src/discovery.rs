//! Passive wiring and per-use checks. The local host owns driver lookup,
//! independent proofs and health polling. The simulation binding never
//! constructs a usable endpoint for a physical catalog.
use super::refused;
use pyo3::prelude::*;
use pyo3::types::PyBool;
use weftlark::capability::{Guard, Live};
use weftlark_wire::{capability, lock, parse};

#[pyfunction]
pub(super) fn resolve_capability(packet: &[u8]) -> String {
    capability::reply(&mut packet.to_vec()).to_string()
}

#[pyclass(module = "_weftlark", frozen)]
pub(super) struct CapabilityPlan(capability::Plan);

#[pymethods]
impl CapabilityPlan {
    #[new]
    fn new(packet: &[u8]) -> PyResult<Self> {
        let input =
            parse::parse(&mut packet.to_vec()).ok_or_else(|| refused("invalid_capability"))?;
        let plan = capability::resolve(&input).map_err(refused)?;
        if input["scope"]["world"] != "simulation" {
            return Err(refused("wrong_world"));
        }
        Ok(Self(plan))
    }

    #[getter]
    fn identity(&self) -> String {
        lock::hex(&self.0.id())
    }

    #[getter]
    fn record(&self) -> String {
        self.0.record().to_string()
    }

    fn assemble(&self, connect: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
        self.0
            .assemble(|name, inputs| connect.call1((name, inputs)).map(|v| v.unbind()))
    }

    fn watch(&self, binding: &[u8]) -> PyResult<DependencyGuard> {
        let id = binding.try_into().map_err(|_| refused("invalid_binding"))?;
        self.0.watch(id).map(DependencyGuard).map_err(refused)
    }
}

#[pyclass(module = "_weftlark")]
pub(super) struct DependencyGuard(Guard);

#[pymethods]
impl DependencyGuard {
    fn check(
        &mut self,
        now: u64,
        binding: &[u8],
        plan: &[u8],
        epoch: u32,
        healthy: &Bound<'_, PyBool>,
    ) -> PyResult<()> {
        let live = match (binding.try_into(), plan.try_into()) {
            (Ok(binding), Ok(plan)) if healthy.is_true() => Some(Live {
                binding,
                plan,
                epoch,
            }),
            _ => None,
        };
        self.0.check(now, live).map_err(refused)
    }
}

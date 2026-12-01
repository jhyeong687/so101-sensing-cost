"""Reduced-order radial compliance for empty, vented miniature beverage cans.

Each can has 12 independent spring-damper facets. A first threshold crossing
moves that facet's spring rest position inward, leaving a permanent set. This
is a parameterized metal-shell surrogate awaiting measured force/displacement;
it is not a continuum material model. Released elastic energy is computed from
the joint's spring potential before/after the change in rest position. A
provisional 80% is assigned to its 0.55 g aluminium facet and decays with a
4 s time constant. Temperature rise uses 900 J/(kg K); contact frictional
heating, conduction between facets and energy from elastic rebound are omitted.
Microphone amplitude is uncalibrated and never used to predict temperature.
All positions are metres in MuJoCo.
"""
import mujoco as mj
import numpy as np

YIELD_M = .0012
REST_SET_M = .0008
HEAT_FRACTION = .8
CP_AL_J_PER_KG_K = 900.
COOL_TAU_S = 4.


class CanShell:
    def __init__(self, model):
        self.model = model
        self.addresses = np.empty((0,12), int)
        if mj.mj_name2id(model, mj.mjtObj.mjOBJ_JOINT, "shell_slide_1_00") >= 0:
            self.addresses = np.array([[model.joint(f"shell_slide_{slot}_{n:02d}").qposadr[0]
                                        for n in range(12)] for slot in (1,2)])
            self.facets = np.array([[model.geom(f"panel_{slot}_{n:02d}").id for n in range(12)]
                                    for slot in (1,2)])
            self.springs = np.array([[model.joint(f"shell_slide_{slot}_{n:02d}").id for n in range(12)]
                                     for slot in (1,2)])
            self.capacity_J_per_K = model.body_mass[model.geom_bodyid[self.facets]] * CP_AL_J_PER_KG_K
        self.count = np.zeros(len(self.addresses), int)
        self.stored_J = np.zeros(self.addresses.shape)
        self.deposited_J = np.zeros(self.addresses.shape)
        self.released_J = np.zeros(self.addresses.shape)
        self.last_t = None

    def update(self, data):
        """Post-step physics update. Emissions contain only the physical source positions."""
        if not len(self.addresses):
            return []
        # Exponential loss into the surroundings, on simulation time (s).
        dt = 0. if self.last_t is None else float(data.time) - self.last_t
        if dt < -1e-10:
            raise ValueError("Create a new CanShell monitor when resetting simulation time")
        self.stored_J *= np.exp(-max(dt, 0.)/COOL_TAU_S)
        self.last_t = float(data.time)
        yield_mask = ((data.qpos[self.addresses] >= YIELD_M)
                      & (self.model.qpos_spring[self.addresses] < REST_SET_M / 2))
        emitting = []
        for slot, n in zip(*np.nonzero(yield_mask)):
            addr = self.addresses[slot,n]
            q = data.qpos[addr]
            k = self.model.jnt_stiffness[self.springs[slot,n]]
            released = .5 * k * ((q-self.model.qpos_spring[addr])**2 - (q-REST_SET_M)**2)
            self.released_J[slot,n] += released
            heat = HEAT_FRACTION * released
            self.deposited_J[slot,n] += heat
            self.stored_J[slot,n] += heat
            self.model.qpos_spring[addr] = REST_SET_M
            self.count[slot] += 1
            emitting.append(data.geom_xpos[self.facets[slot,n]].copy())
        return emitting

    def temperature_offsets(self):
        """Current exterior panel temperature increments by MuJoCo geom ID, in kelvin."""
        if not len(self.addresses):
            return {}
        delta = self.stored_J / self.capacity_J_per_K
        return {int(self.facets[i,j]): float(delta[i,j]) for i,j in zip(*np.nonzero(delta))}

    def telemetry(self, data):
        """Privileged commissioning channel; never serialized to the robot agent."""
        if not len(self.addresses):
            return {"indent_mm": [], "sectors_mm": [], "residual_mm": [], "events": [],
                    "temperature_rise_mK": [], "sector_rise_mK": [], "plastic_heat_mJ": [], "elastic_release_mJ": []}
        sectors = np.maximum(data.qpos[self.addresses], 0.) * 1000
        rise_mK = self.stored_J / self.capacity_J_per_K * 1000
        return {"temperature_rise_mK": rise_mK.max(axis=1).tolist(), "sector_rise_mK": rise_mK.tolist(),
                "plastic_heat_mJ": (1000*self.deposited_J.sum(axis=1)).tolist(),
                "elastic_release_mJ": (1000*self.released_J.sum(axis=1)).tolist(), "indent_mm": sectors.max(axis=1).tolist(), "sectors_mm": sectors.tolist(),
                "residual_mm": (self.model.qpos_spring[self.addresses].max(axis=1)*1000).tolist(),
                "events": self.count.tolist()}

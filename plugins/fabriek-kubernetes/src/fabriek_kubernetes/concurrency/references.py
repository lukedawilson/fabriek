"""Run-reference ConfigMaps declare that a run is using a profile.

A reference is not a lock. It carries a TTL and is renewed in the background.
State changes go through the explicit state machine in ``state.py``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from fabriek.plugin import BackendExecutionError

from ..errors import ReferenceConflictError

from ..cluster.gateway import ClusterGateway
from ..identity import normalize
from ..settings import LeaseSettings
from .keys import RunKey
from .state import RunReferenceState, transition


@dataclass
class RunReferenceStore:
    gateway: ClusterGateway
    key: RunKey
    session_id: str
    owner_token: str
    settings: LeaseSettings
    profile_label: str = "deny"
    profile_generation: str = ""

    def _name(self) -> str:
        return self.key.reference_name(self.session_id)

    def _labels(self) -> dict:
        return {
            "fabriek.io/role": "run-reference",
            "fabriek.io/run": normalize(self.key.run_id),
            "fabriek.io/session": normalize(self.session_id),
            "fabriek.io/profile": self.profile_label,
        }

    def _expires_at(self) -> str:
        return str(int(time.time()) + self.settings.reference_ttl_seconds)

    def _manifest(self, state: str) -> dict:
        return {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": self._name(), "namespace": self.key.namespace,
                         "labels": self._labels()},
            "data": {
                "state": state,
                "expiresAt": self._expires_at(),
                "profileLabel": self.profile_label,
                "profileGeneration": self.profile_generation,
                "clusterId": self.key.cluster_id,
                "runId": self.key.run_id,
                "sessionId": self.session_id,
                "ownerToken": self.owner_token,
            },
        }

    def publish(self) -> None:
        self.gateway.apply_config_map(
            self._manifest(RunReferenceState.PREPARING.value))

    def set_generation(self, generation: str) -> None:
        self._patch({"data": {"profileGeneration": generation}})
        self.profile_generation = generation

    def _current_state(self) -> RunReferenceState:
        state = self.gateway.get_config_map(self._name(), self.key.namespace)
        if state is None:
            raise BackendExecutionError(
                f"run reference {self._name()!r} disappeared")
        try:
            return RunReferenceState(state.data.get(
                "state", RunReferenceState.PREPARING.value))
        except ValueError as exc:
            raise BackendExecutionError(
                f"run reference {self._name()!r} has an unknown state",
            ) from exc

    def activate(self) -> None:
        target = transition(self._current_state(), RunReferenceState.ACTIVE)
        self._patch({"data": {"state": target.value,
                              "expiresAt": self._expires_at()}})

    def renew(self) -> None:
        self._patch({"data": {"expiresAt": self._expires_at()}})

    def drain(self) -> None:
        current = self._current_state()
        if current is RunReferenceState.PREPARING:
            # A run that never activated still transitions straight to the
            # terminal state; it is not a valid active-to-draining move.
            target = transition(current, RunReferenceState.DELETED)
            self._patch({"data": {"state": target.value}})
            return
        target = transition(current, RunReferenceState.DRAINING)
        self._patch({"data": {"state": target.value}})

    def _require_owner(self, state) -> None:
        """Refuse to mutate a reference another owner has republished.

        Adoption republishes the same run/session ConfigMap with a new
        ``ownerToken``. A stale store can reread the new resourceVersion; the
        owner check is what stops its teardown or heartbeat from acting on the
        new holder's reference.
        """
        if state.data.get("ownerToken") != self.owner_token:
            raise ReferenceConflictError(
                f"run reference {self._name()!r} belongs to another owner; "
                "refusing to mutate it")

    def delete(self) -> None:
        for attempt in range(2):
            state = self.gateway.get_config_map(
                self._name(), self.key.namespace)
            if state is None:
                return
            self._require_owner(state)
            try:
                self.gateway.delete_config_map(
                    self._name(), self.key.namespace,
                    state.resource_version)
                return
            except ReferenceConflictError:
                if attempt == 1:
                    raise

    def _patch(self, patch: dict) -> None:
        for attempt in range(2):
            state = self.gateway.get_config_map(
                self._name(), self.key.namespace)
            if state is None:
                raise BackendExecutionError(
                    f"run reference {self._name()!r} disappeared")
            self._require_owner(state)
            try:
                self.gateway.patch_config_map(
                    self._name(), self.key.namespace, patch,
                    state.resource_version)
                return
            except ReferenceConflictError:
                if attempt == 1:
                    raise

    def is_live(self) -> bool:
        state = self.gateway.get_config_map(self._name(), self.key.namespace)
        if state is None:
            return False
        try:
            expires = int(state.data.get("expiresAt", "0"))
        except ValueError:
            return False
        return expires > int(time.time()) and state.data.get(
            "state") != RunReferenceState.DELETED.value

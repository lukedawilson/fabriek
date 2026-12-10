"""fabriek-kubernetes: an external Kubernetes/AKS execution backend plugin.

The package implements the public :mod:`fabriek.plugin` provider and session
contract. Production modules import only ``fabriek.plugin``, the standard
library, and this package; ``cluster/gateway.py`` is the only module that
imports the Kubernetes client. Fabriek core gains no Kubernetes dependency.
"""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]

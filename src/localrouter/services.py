"""Services shared by LocalRouter's route handlers."""

from dataclasses import dataclass

import httpx

from .auth import Sessions, SetupCode
from .builds import HardwareGate
from .config import Config
from .core.interfaces import EngineAdapter
from .core.records import ModelEntry
from .progress import Progress
from .routing.dispatcher import Dispatcher
from .routing.slots import SlotService
from .store.db import Store


@dataclass
class Services:
    config: Config
    store: Store
    catalog: dict[str, ModelEntry]
    engines: dict[str, EngineAdapter]
    gate: HardwareGate
    slots: SlotService
    dispatcher: Dispatcher
    progress: Progress
    sessions: Sessions
    setup_code: SetupCode
    client: httpx.AsyncClient

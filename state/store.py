"""StateStore interface (contract owner: Ram). Implementations: in-memory, DynamoDB."""
from abc import ABC, abstractmethod

class VersionConflict(Exception): pass
class LeaseHeld(Exception): pass
class AlreadyExists(Exception): pass

class StateStore(ABC):
    @abstractmethod
    def create_task(self, task_id, ticket_text, region): ...
    @abstractmethod
    def get_task(self, task_id): ...
    @abstractmethod
    def write_intent(self, task_id, iteration, intent): ...      # AlreadyExists if present
    @abstractmethod
    def get_effect(self, task_id, iteration): ...
    @abstractmethod
    def write_effect(self, task_id, iteration, effect): ...      # AlreadyExists if present
    @abstractmethod
    def write_checkpoint(self, task_id, expected_version, checkpoint): ...  # VersionConflict
    @abstractmethod
    def get_checkpoint(self, task_id): ...
    @abstractmethod
    def claim_lease(self, task_id, owner, ttl_s): ...            # LeaseHeld if valid lease
    @abstractmethod
    def renew_lease(self, task_id, owner, ttl_s): ...
    @abstractmethod
    def find_recoverable(self): ...  # query status index: RUNNING with expired lease

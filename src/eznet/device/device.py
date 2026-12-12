from dataclasses import dataclass
from functools import cached_property

from .drivers import SSH


@dataclass
class Device:
    name: str
    ip: str | None = None
    user_name: str | None = None
    user_pass: str | None = None
    root_pass: str | None = None

    @cached_property
    def ssh(self) -> SSH:
        return SSH(self)

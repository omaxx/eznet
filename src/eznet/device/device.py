from dataclasses import dataclass, field
from functools import cached_property

from mashumaro import field_options, pass_through
from mashumaro.config import BaseConfig

from .action import Action
from .drivers import SSH


@dataclass
class Device:
    name: str
    # mashumaro tries union variants in order and drops errors (a dict becomes a list of its keys): pass ip
    # through unchanged and check it in __post_init__
    ip: str | list[str] | dict[int | str, str] | None = field(
        default=None, metadata=field_options(deserialize=pass_through)
    )
    user_name: str | None = None
    user_pass: str | None = None
    root_pass: str | None = None
    site: str | None = None

    ips: dict[int | str, str] = field(init=False)

    def __post_init__(self) -> None:
        if self.ip is None:
            self.ips = {0: self.name}
        elif isinstance(self.ip, str):
            self.ips = {0: self.ip}
        elif isinstance(self.ip, list) and all(isinstance(value, str) for value in self.ip):
            self.ips = {key: value for key, value in enumerate(self.ip)}
        elif isinstance(self.ip, dict) and all(
            isinstance(key, int | str) and isinstance(value, str) for key, value in self.ip.items()
        ):
            self.ips = {key: value for key, value in self.ip.items()}
        else:
            raise TypeError(f"{self.name}: ip: expected str, list[str] or dict[int | str, str], got {self.ip!r}")

    class Config(BaseConfig):
        forbid_extra_keys = True

    def __str__(self) -> str:
        return self.id

    @property
    def id(self) -> str:
        return self.name if self.site is None else f"{self.site}.{self.name}"

    @cached_property
    def ssh(self) -> SSH:
        return SSH(self)

    async def do[R](self, action: Action[R]) -> R:
        return await action(self)

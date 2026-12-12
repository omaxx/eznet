from dataclasses import dataclass, field
from functools import cached_property

from .action import Action
from .drivers import SSH


@dataclass
class Device:
    name: str
    ip: str | list[str] | dict[int | str, str] | None = None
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
        elif isinstance(self.ip, list):
            self.ips = {key: value for key, value in enumerate(self.ip)}
        elif isinstance(self.ip, dict):
            self.ips = {key: value for key, value in self.ip.items()}
        else:
            raise ValueError()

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

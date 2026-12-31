#!/usr/bin/env python3
"""Simple Textual menu to run the eLO install script.

Usage:
  python3 tools/elo_install_menu.py
  python3 tools/elo_install_menu.py --run   # run install immediately (non-menu)
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Footer, Header, Label, RichLog, Static

DEFAULT_INSTALL_CMD = (
    "curl -fsSL https://raw.githubusercontent.com/leonguyen/eLO/refs/heads/main/install.sh | bash"
)


class InstallMenuApp(App):
    CSS = """
    Screen { align: center middle; }
    #panel { width: 100; max-width: 120; height: auto; border: round $accent; padding: 1 2; }
    #title { text-style: bold; margin-bottom: 1; }
    #cmd { color: $text-muted; margin-bottom: 1; }
    #buttons { height: auto; margin: 1 0; }
    Button { margin-right: 1; }
    #status { margin: 1 0; color: $warning; }
    RichLog { height: 18; border: solid $panel; background: $surface; }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "run_install", "Run install"),
        Binding("c", "clear_log", "Clear log"),
    ]

    def __init__(self, install_cmd: str = DEFAULT_INSTALL_CMD) -> None:
        super().__init__()
        self.install_cmd = install_cmd
        self._running = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="panel"):
            yield Label("eLO installer menu", id="title")
            yield Static(f"Command: {self.install_cmd}", id="cmd")
            with Horizontal(id="buttons"):
                yield Button("Run install.sh", id="run", variant="success")
                yield Button("Clear log", id="clear", variant="primary")
                yield Button("Quit", id="quit", variant="error")
            yield Static("Status: idle", id="status")
            yield RichLog(id="log", highlight=True, markup=True, wrap=True)
        yield Footer()

    def _set_status(self, text: str) -> None:
        self.query_one("#status", Static).update(f"Status: {text}")

    def _log(self, line: str) -> None:
        self.query_one("#log", RichLog).write(line)

    def action_clear_log(self) -> None:
        self.query_one("#log", RichLog).clear()
        self._set_status("log cleared")

    def action_run_install(self) -> None:
        self._start_install()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "run":
            self._start_install()
        elif event.button.id == "clear":
            self.action_clear_log()
        elif event.button.id == "quit":
            self.exit()

    def _start_install(self) -> None:
        if self._running:
            self._log("[yellow]Install already running.[/]")
            return
        if not shutil.which("curl") or not shutil.which("bash"):
            self._set_status("missing curl or bash")
            self._log("[red]Error: curl and bash are required.[/]")
            return
        self._running = True
        self._set_status("running install ...")
        self._log(f"[bold cyan]$ {self.install_cmd}[/]")
        self.run_install()

    @work(exclusive=True, thread=False)
    async def run_install(self) -> None:
        log = self.query_one("#log", RichLog)
        try:
            proc = await asyncio.create_subprocess_shell(
                self.install_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env={**os.environ},
            )
            assert proc.stdout is not None
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                log.write(line.decode(errors="replace").rstrip("\n"))
            code = await proc.wait()
            if code == 0:
                self._set_status("completed successfully")
                log.write("[bold green]Install finished (exit 0).[/]")
            else:
                self._set_status(f"failed (exit {code})")
                log.write(f"[bold red]Install failed (exit {code}).[/]")
        except Exception as exc:  # noqa: BLE001
            self._set_status("error")
            log.write(f"[bold red]Error: {exc}[/]")
        finally:
            self._running = False


def _run_direct(cmd: str) -> int:
    proc = os.system(cmd)
    # os.system returns wait status; normalize to exit code
    return proc >> 8 if os.name != "nt" else proc


def main() -> None:
    parser = argparse.ArgumentParser(description="Textual menu for the eLO installer")
    parser.add_argument("--run", action="store_true", help="Run the install command directly (no TUI)")
    parser.add_argument("--cmd", default=DEFAULT_INSTALL_CMD, help="Install command to run")
    args = parser.parse_args()
    if args.run:
        raise SystemExit(_run_direct(args.cmd))
    InstallMenuApp(install_cmd=args.cmd).run()


if __name__ == "__main__":
    main()

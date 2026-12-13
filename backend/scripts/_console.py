from argparse import HelpFormatter

from rich.console import Console
from rich.markdown import Markdown

console = Console()


class MarkdownHelpFormatter(HelpFormatter):
    def _fill_text(self, text: str, width: int, indent: str) -> str:
        with console.capture() as capture:
            console.print(Markdown(text, hyperlinks=console.is_terminal))
        text = capture.get()

        return "".join(indent + line for line in text.splitlines(keepends=True))

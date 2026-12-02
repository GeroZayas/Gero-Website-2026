import markdown
import pygments.lexers
from rich import print

from services.odin_lexer import OdinLangLexer

# Register once at startup (maps alias -> (module, class_name, aliases, filenames, mimetypes))
pygments.lexers._lexer_cache["OdinLangLexer"] = OdinLangLexer
pygments.lexers.LEXERS["OdinLangLexer"] = (
    "services.odin_lexer",
    "Odin",
    ("odin", "odinlang"),
    ("*.odin",),
    (),
)


def render_markdown_html(source):
    """CONVERTS MD Doc to HTML"""
    md = markdown.Markdown(
        extensions=[
            "extra",
            "toc",
            "codehilite",
        ],
        extension_configs={
            "codehilite": {
                "guess_lang": False,
                "use_pygments": True,
            },
        },
    )

    return md.convert(source)


def main():
    src = ""

    with open("data/blog_posts/test.md", "r") as file:
        src = file.read()

    html = render_markdown_html(source=src)
    with open("test.html", "w") as file:
        file.write(html)
        print(f"WROTE {len(html)} into file.")


if __name__ == "__main__":
    main()

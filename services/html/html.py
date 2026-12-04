def div(inner_content: str, classes: str = ""):
    html = f'<div class="{classes}">'
    html += inner_content
    html += "</div>"
    return html


def anchor(innerContent: str, classes: str = ""):
    html = f'<a target="_blank" href="{innerContent}" class="{classes}">'
    html += innerContent
    html += "</a>"
    return html

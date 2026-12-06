import json  # noqa: I001
import os
import secrets
from collections import defaultdict
from time import sleep
from typing import Literal
from html import escape

from starlette.templating import _TemplateResponse
import uvicorn
from datastar_py.fastapi import (
    DatastarResponse,
    ReadSignals,
    datastar_response,
    read_signals,
)
from datastar_py.fastapi import ServerSentEventGenerator as SSE
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, status, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import StreamingResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from icecream import ic
from jinja2 import Environment, FileSystemLoader
from rich import print
from starlette.middleware.sessions import SessionMiddleware

from services.db import db
from services.html import html as html_procs
from services.markdown_html_factory import md_html_factory as md_html

ic.configureOutput(includeContext=True, contextAbsPath=False)

load_dotenv()

ADMIN_USER = os.environ["ADMIN_NAME"]
ADMIN_PASS = os.environ["ADMIN_PASS"]
SECRET_KEY = os.environ["SECRET_KEY"]


# ================= NOTES GERO TO DO, FIX ME and ELSE ===============================================

# TODO: IMPORTANT -> ADD AUTHENTICATION AND AUTHORIZATION to every path!
# TODO: ADD Cache for operations related to DB and others :)
# TODO: In Blog route, the description of the blog post, -> render that correctly as HTML, not MD

# ===================================================================================================


# UTILITIES
# ===================================================================================================
def print_sep(to_print: str | list) -> Literal[0]:
    is_str = isinstance(to_print, str)
    is_list = isinstance(to_print, list)
    if is_str:
        print("=" * 120)
        print(to_print)
        print("=" * 120)
    elif is_list:
        print("=" * 120)
        for e in to_print:
            print(e)
        print("=" * 120)

    return 0


def require_admin_page(request: Request):
    if not request.session.get("is_admin", False):
        raise HTTPException(status.HTTP_303_SEE_OTHER, headers={"Location": "/login"})


def require_admin_api(request: Request):
    if not request.session.get("is_admin", False):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "NOT ALLOWED. MUST BE ADMIN")


counters = defaultdict(
    int
)  # HELPS WITH KNOWING HOW MANY TIMES SOMETHING HAS BEEN CALLED


def start_log_file():
    with open("log.log", "w") as log_file:
        log_file.write("=== SESSION INIT ===" + "\n")


start_log_file()


def write_to_log_file(data: str):
    counters[data] = 1 + counters[data] or 0
    with open("log.log", "a") as log_file:
        log_file.write(data + "\n")
        log_file.write(f"Called {counters[data]}")
        log_file.write("-" * 120)
        log_file.write("\n")
    return {"message": "WROTE to LOG FILE"}


# ===================================================================================================
# --- APP INIT ---
app = FastAPI(title="Gero Zayas")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(
    env=Environment(
        loader=FileSystemLoader(
            [
                "templates",
                "templates/jinja_components",
                "data/blog_posts",
            ]
        )
    )
)

origins = [
    "http://localhost:8000",
    "https://localhost:8000",
]

# secrets.token_hex(32)
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(GZipMiddleware, minimum_size=500)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Strict-Transport-Security"] = (
        "max-age=63072000; includeSubDomains"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-eval' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
    )
    return response


# --- ROUTES ---


@app.post("/login")
def login(
    request: Request,
    username: str = Form(),
    password: str = Form(),
):
    is_pass_correct = secrets.compare_digest(password, ADMIN_PASS)
    is_user_correct = secrets.compare_digest(username, ADMIN_USER)
    if not (is_pass_correct and is_user_correct):
        # raise HTTPException(status.HTTP_403_FORBIDDEN)
        return RedirectResponse("/not-allowed", 303)
    else:
        request.session["is_admin"] = True
        return RedirectResponse("/admin", 303)


@app.get("/login")
def login_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="login.html",
    )


@app.get("/not-allowed")
def not_allowed_page(request: Request):
    return templates.TemplateResponse(request=request, name="not_allowed.html")


@app.get("/admin/logout")
def logout(request: Request):
    request.session["is_admin"] = False
    return RedirectResponse("/home")


@app.get("/admin", dependencies=[Depends(require_admin_page)])
def db_admin(request: Request):
    context = {}
    return templates.TemplateResponse(
        request=request, name="admin.html", context=context
    )


@app.get("/")
@app.get("/home")
def home(request: Request):
    context = {"message": "hello world, this is working"}
    return templates.TemplateResponse(
        request=request, name="home.html", context=context
    )


@app.get("/about")
def about(request: Request):
    context = {"message": "hello world, this is about page"}
    return templates.TemplateResponse(
        request=request, name="about.html", context=context
    )


@app.get("/projects")
def projects(request: Request):
    dict_db_projects_entries = db.execute_query(
        db.SELECT_QUERY, table="projects", values={}
    )

    context = {
        "message": "hello world, this is about page",
        "projects": dict_db_projects_entries,
    }
    return templates.TemplateResponse(
        request=request, name="projects.html", context=context
    )


# BLOG ROUTES ------------------------------------------------------------------------------
def return_dict_db_blog_entries():
    write_to_log_file("CALLING -> return_dict_db_blog_entries()")
    dict_db_blog_entries = db.execute_query(
        db.SELECT_QUERY_BLOG_POSTS_DESC, table="gero_blog", values={}
    )
    # ic(dict_db_blog_entries)
    return dict_db_blog_entries


dict_db_blog_entries = return_dict_db_blog_entries()


def return_blog_entries_tags_dict():
    write_to_log_file("CALLING -> return_blog_entries_tags_dict()")
    dict_db_blog_entries_tags_dict = defaultdict(int)
    for bp in dict_db_blog_entries:
        for t in str.split(bp["tags"], ","):
            dict_db_blog_entries_tags_dict[t] = 1 + dict_db_blog_entries_tags_dict.get(
                t, 0
            )

    # ic(dict_db_blog_entries_tags_dict)
    return dict_db_blog_entries_tags_dict


dict_db_blog_entries_tags_dict = return_blog_entries_tags_dict()


@app.get("/blog")
async def blog(request: Request, signals: ReadSignals):
    context = {
        "message": "This is blog page",
        "blog_posts": dict_db_blog_entries,
        "tags": dict_db_blog_entries_tags_dict,
    }
    return templates.TemplateResponse(
        request=request, name="blog.html", context=context
    )


def blog_post_stream(
    search_term: str, selected_tag: str = "all", current_page: int = 1
):
    blog_post_card_classes = (
        "items-center flex max-w-l overflow-hidden rounded-lg bg-linear-to-r from-white to-slate-50 transition-all ",
        "duration-300 ease-in-out border border-gray-100 ",
    )
    cards_html = """<div id="blog-posts-cards-area" 
        class="grid grid-cols-1 gap-3">"""

    PAGE_SIZE = 10
    PAGE_START = current_page * PAGE_SIZE - PAGE_SIZE
    PAGE_END = PAGE_START + PAGE_SIZE

    ic(type(selected_tag))

    if selected_tag != "all":
        selected_titles = [
            post
            for post in dict_db_blog_entries
            if selected_tag.lower() in post["tags"].lower()
        ]
    else:
        selected_titles = [
            post
            for post in dict_db_blog_entries
            if search_term.lower() in post["title"].lower()
            or search_term.lower() in post["tags"].lower()
        ]

    print("=================")
    # ic(selected_titles)
    print("=================")

    for post in selected_titles[PAGE_START:PAGE_END]:
        cards_html += f"""
                <div class="{blog_post_card_classes}">
                    <div class="p-2 pl-5">
                        <a href="blog/{post["id"]}"
                            class="font-bold text-2xl text-red-700 transition-all duration-300 ease-in-out hover:underline hover:text-gray-600">
                            {escape(post["title"])}
                        </a>
                        <p class="text-xs text-cyan-800">{escape(post["tags"])}</p>
                        <p class="text-xs text-yellow-600">{escape(post["created_at"])}</p>
                    </div>
                </div>
                """
        # html += "<br>"

    cards_html += """</div>"""
    yield SSE.patch_elements(cards_html)
    yield SSE.patch_signals({"remaining": len(selected_titles) - PAGE_END})


@app.get("/blog-post-card-render", response_class=StreamingResponse)
async def blog_post_card_render(request: Request, signals: ReadSignals):
    ic(signals)
    signals = signals or {}
    return DatastarResponse(
        blog_post_stream(
            signals["searchTerm"], signals["selected-tag"], signals["current-page"]
        )
    )


@app.get("/blog/{blog_id}")
def blog_post(blog_id: str, request: Request):
    blog_post = {
        "id": blog_id,
    }
    ic(blog_id)

    ai_generated = None

    for r in dict_db_blog_entries:
        if str(r["id"]) == blog_id:
            ai_generated = r["ai_generated"]

    context = {
        "message": "hello world, this is blog page",
        "blog_post": blog_post,
        "ai_generated": ai_generated,
    }
    return templates.TemplateResponse(
        request=request, name="blog_post.html", context=context
    )


@app.get("/blog-post-creator", dependencies=[Depends(require_admin_api)])
async def blog_post_creator(request: Request):
    context = {"message": "hello world, this is blog page", "blog_post": ""}
    return templates.TemplateResponse(
        request=request, name="blog_post_creator.html", context=context
    )


@datastar_response
@app.post(
    "/blog-post-creator-submit-content", dependencies=[Depends(require_admin_api)]
)
async def blog_post_creator_insert_new_post(signals: ReadSignals):
    print("*" * 100)
    title = (signals.get("blogPostCreatorTitle") or "").strip()  # type: ignore
    content = (signals.get("blogPostCreatorContent") or "").strip()  # type: ignore
    tags = [e.strip() for e in (signals.get("blogPostCreatorTags")).split(",")] or []  # type: ignore
    lang = (signals.get("blogPostCreatorLang") or "").strip()  # type: ignore
    ai_generated = (signals.get("blogPostCreatorAiGenerated") or "").strip()  # type: ignore
    # assert(title != "")

    ic(title)
    ic(content)
    ic(tags)
    ic(lang)
    ic(ai_generated)

    new_blog_post_data = {
        "title": title,
        "content": content,
        "tags": ",".join(tags),
        "lang": lang.upper(),
        "ai_generated": int(ai_generated),
    }

    res_insert = db.insert_row_to_blog_db(data=new_blog_post_data)

    print(res_insert)
    # TODO: add a patch signals piece of logic to see confirmation in the frontend
    print("*" * 100)


# EXAMPLE FROM DOCS:
# ------------------
# @app.get('/do-you-read-me')
# @datastar_response
# async def open_doors(request):
#     yield SSE.patch_signals({"hal": "Affirmative, Dave. I read you."})
#     await asyncio.sleep(1)
#     yield SSE.patch_signals({"hal": "..."})


@app.post(
    "/blog-post-creator-delete-post/{blog_id}",
    dependencies=[Depends(require_admin_api)],
)
async def blog_post_creator_delete(blog_id: int, request: Request):
    res_delete = db.delete_row_in_blog_db(row_id=blog_id)
    print(res_delete)
    # TODO: add a patch signals piece of logic to see confirmation in the frontend
    return {"status": "OK", "action_completed": f"deleted blog id: {blog_id}"}


# end of BLOG ROUTES ------------------------------------------------------------------------------


@app.get("/project-creator", dependencies=[Depends(require_admin_api)])
async def project_creator(request: Request):
    context = {"message": "hello world, this is the project page", "project": ""}
    return templates.TemplateResponse(
        request=request, name="project_creator.html", context=context
    )


@datastar_response
@app.post("/project-creator-submit-content", dependencies=[Depends(require_admin_api)])
async def project_creator_insert_new_project(signals: ReadSignals):
    print("*" * 100)
    name = (signals.get("projectCreatorName")).strip()  # type: ignore
    description = (signals.get("projectCreatorDescription")).strip()  # type: ignore
    tags = [e.strip() for e in (signals.get("projectCreatorTags")).split(",")]  # type: ignore
    link = signals.get("projectCreatorLink").strip()  # type: ignore

    new_project_data = {
        "name": name,
        "description": description,
        "tags": ",".join(tags),
        "link": link,
    }

    print_sep(tags)

    res_insert = db.insert_row_to_projects_table_db(data=new_project_data)

    log_message = """
    CALLING:
    `db.insert_row_to_db(data=new_project_data)`
    Opening DB and WRITING to it.
    """
    write_to_log_file(log_message)

    print(res_insert)
    # TODO: add a patch signals piece of logic to see confirmation in the frontend
    print("*" * 100)


# RESOURCES ROUTES ------------------------------------------------------------------------------
temp_resources_db = {
    "Python": [
        {
            "title": "Python Official Documentation",
            "link": "https://www.python.org",
            "notes": "The official docs from Python",
        },
        {
            "title": "Real Python",
            "link": "https://realpython.com/",
            "notes": "Real Python with courses and more",
        },
    ],
    "JS": [
        {
            "title": "Official MDN Docs",
            "link": "https://developer.mozilla.org/en-US/docs/Web/JavaScript",
            "notes": "This is good",
        },
    ],
}


@app.get("/resources")
def resources(request: Request):
    context = {"message": "hello world, this is resources", "resources": {}}
    return templates.TemplateResponse(
        request=request, name="resources.html", context=context
    )


# def div(inner_content: str, classes: str = ""):
#     html = f'<div class="{classes}">'
#     html += inner_content
#     html += "</div>"
#     return html


# def anchor(innerContent: str, classes: str = ""):
#     html = f'<a target="_blank" href="{innerContent}" class="{classes}">'
#     html += innerContent
#     html += "</a>"
#     return html


def resources_groups_stream():
    svg_chevron_icon_html_piece = """    
                <!-- Custom Chevron Icon -->
                <svg 
                    class="h-5 w-5 text-gray-500 transition-transform duration-200 group-open:rotate-180" 
                    fill="none" 
                    viewBox="0 0 24 24" 
                    stroke="currentColor"
                    >
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 9l-7 7-7-7" />
                </svg>
            """
    resources_html = """<div id="resources-groups-area">
    """

    summary_close = "</summary>"

    inner_div = """<div class="mt-3 text-sm leading-relaxed text-gray-600">
    """

    html_close = """
            </div>
        </details>
    """

    for group, inner_cards in temp_resources_db.items():
        resources_html += """
        <details class="group rounded-lg border border-gray-200 bg-white p-4 open:shadow-sm">
            <summary class="flex cursor-pointer list-none items-center justify-between font-medium text-gray-900 [&::-webkit-details-marker]:hidden">
        """
        resources_html += f"""
        <span class="text-2xl">{group}</span>
        """
        resources_html += svg_chevron_icon_html_piece
        resources_html += summary_close
        resources_html += inner_div

        for inner_card in inner_cards:
            resources_html += html_procs.div(
                inner_content=f"➡️ {inner_card['title']}", classes="text-xl"
            )
            resources_html += html_procs.anchor(
                inner_card["link"], classes="text-blue-600 hover:underline"
            )
            resources_html += html_procs.div(
                inner_card["notes"], classes="text-gray-400"
            )

        resources_html += html_close
        resources_html += "<br>"

    resources_html += "</div>"

    yield SSE.patch_elements(resources_html)


@app.get("/resources-groups-render", response_class=StreamingResponse)
async def resources_groups_render(request: Request, signals: ReadSignals):
    # ic(signals)
    return DatastarResponse(resources_groups_stream())


@app.get("/resources-creator", dependencies=[Depends(require_admin_api)])
async def resources_creator(request: Request):
    context = {}
    return templates.TemplateResponse(
        request=request, name="resources_entry_creator.html", context=context
    )


# /resources-entry-creator-submit-content


@datastar_response
@app.post(
    "/resources-entry-creator-submit-content", dependencies=[Depends(require_admin_api)]
)
async def resources_creator_insert_new_resource(signals: ReadSignals):
    group_name = (signals.get("resourcesEntryCreatorGroupName")).strip()  # type: ignore
    title = (signals.get("resourcesEntryCreatorTitle")).strip()  # type: ignore
    notes = (signals.get("resourcesEntryCreatorNotes")).strip()  # type: ignore
    link = signals.get("resourcesEntryCreatorLink").strip()  # type: ignore

    new_resource_data = {
        "group_name": group_name,
        "title": title,
        "notes": notes,
        "link": link,
    }

    res_insert = db.insert_row_to_resources_table_db(data=new_resource_data)

    print(res_insert)
    # TODO: add a patch signals piece of logic to see confirmation in the frontend
    print("*" * 100)


# end of RESOURCES ROUTES ------------------------------------------------------------------------


# --- EXECUTING  ---

if __name__ == "__main__":
    PORT = "8000"
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", PORT)),
    )

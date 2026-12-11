"""Send one article to CSDN as a draft, then read it back.

Defaults to a draft on purpose. Publishing is a separate flag because CSDN's
``status: 0`` means "online", the interface cannot take an article back offline,
and a mistyped field that still answers 200 is indistinguishable from success
until someone looks at the page.

Cookie: pass ``--cookie-file`` (a text file holding the Cookie header value) or
set ``PAPERTRANS_CSDN_COOKIE``. It is never written to disk by this script and
never printed.

Examples:
    python scripts/csdn_draft.py --check
    python scripts/csdn_draft.py --file data/papers/<id>/translated.md --skip-images
    python scripts/csdn_draft.py --file .../translated.md --tags 论文翻译,多模态 --publish
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.csdn_client import (  # noqa: E402
    CsdnAuthError,
    CsdnClient,
    CsdnError,
    build_payload,
)
from app.services.csdn_format import (  # noqa: E402
    ArticleError,
    check_math_fidelity,
    prepare_article,
    replace_images,
)
from app.services.csdn_math import KatexRenderer  # noqa: E402
from app.services.csdn_publish import transfer_images  # noqa: E402

DRAFT_STATE = {0: "已发布", 1: "已发布", 2: "草稿", 6: "审核未通过", 16: "审核中"}


def read_cookie(args: argparse.Namespace) -> str:
    if args.cookie_file:
        return Path(args.cookie_file).read_text(encoding="utf-8").strip()
    env = os.environ.get("PAPERTRANS_CSDN_COOKIE", "").strip()
    if env:
        return env
    raise SystemExit("没有 Cookie：用 --cookie-file 指定文件，或设置 PAPERTRANS_CSDN_COOKIE")


def newest_translation() -> Path:
    candidates = sorted(
        ROOT.glob("data/papers/*/translated.md"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    if not candidates:
        raise SystemExit("data/papers 下没有 translated.md，用 --file 指定")
    return candidates[0]


def main() -> int:
    parser = argparse.ArgumentParser(description="把一篇译文发到 CSDN（默认只存草稿）")
    parser.add_argument("--file", type=Path, default=None)
    parser.add_argument("--title", default=None)
    parser.add_argument("--tags", default="论文翻译,论文阅读")
    parser.add_argument("--source-url", default="")
    parser.add_argument("--license", default="")
    parser.add_argument("--cookie-file", default=None)
    parser.add_argument("--check", action="store_true", help="只验证 Cookie，不发文章")
    parser.add_argument("--skip-images", action="store_true", help="不上传图片，先验证正文与公式")
    parser.add_argument("--publish", action="store_true", help="直接公开发布（默认存草稿）")
    parser.add_argument("--id", default="", help="更新已有文章而不是新建")
    parser.add_argument("--yes", action="store_true", help="发布时跳过确认提示")
    args = parser.parse_args()

    try:
        client = CsdnClient(read_cookie(args))
    except CsdnAuthError as error:
        print(f"配置问题：{error}")
        return 2

    with client:
        if args.check:
            try:
                articles = client.list_articles(page=1, size=5)
            except CsdnAuthError as error:
                print(f"Cookie 无效：{error}")
                return 3
            except CsdnError as error:
                print(f"检查失败：{error}")
                return 1
            print(f"Cookie 可用，最近文章 {len(articles)} 篇")
            for item in articles[:3]:
                print(f"  {item.get('articleId')}  {item.get('title')}")
            return 0

        path = args.file or newest_translation()
        source = path.read_text(encoding="utf-8")
        renderer = KatexRenderer(ROOT)
        math_renderer = renderer.render if renderer.available else None
        if math_renderer is None:
            print("警告：没有找到 Node 或 KaTeX，公式会以 $...$ 原文显示")
        try:
            article = prepare_article(
                source,
                title=args.title,
                tags=[tag for tag in args.tags.split(",") if tag.strip()],
                source_url=args.source_url,
                license_note=args.license,
                math_renderer=math_renderer,
            )
        except ArticleError as error:
            print(f"预检失败：{error}")
            return 2

        print(f"公式    {article.math_total} 处，KaTeX 渲染 {article.math_rendered} 处")
        problems = check_math_fidelity(article.markdown, article.html)
        if problems:
            print(f"公式保真检查未通过（{len(problems)} 个），先修再发：")
            for item in problems[:5]:
                print(f"  ✗ {item}")
            return 1

        markdown = article.markdown
        if article.images and not args.skip_images:
            mapping, failed = transfer_images(client, path.parent, article.images)
            print(f"图片  {len(mapping)} 张已转存，{len(failed)} 张失败")
            for ref in failed[:5]:
                print(f"      失败 {ref}")
            markdown = replace_images(markdown, mapping)
            article = prepare_article(
                markdown,
                title=article.title,
                tags=article.tags,
                description=article.description,
                append_footer=False,
                math_renderer=math_renderer,
            )
        elif article.images:
            print(f"跳过 {len(article.images)} 张图片，正文里的本地路径在 CSDN 上会是裂图")

        if args.publish and not args.yes:
            print("这是公开发布，会立刻对所有人可见，且接口无法撤回。确认请加 --yes")
            return 2

        payload = build_payload(
            title=article.title,
            markdown=article.markdown,
            html=article.html,
            tags=article.tags,
            description=article.description,
            publish=args.publish,
            read_type="public",
            article_id=args.id,
        )
        print(f"提交  {len(payload['content']) + len(payload['markdowncontent'])} 字符，"
              f"{'发布' if args.publish else '存草稿'}")

        try:
            result = client.save_article(payload)
        except CsdnAuthError as error:
            print(f"登录态失效：{error}")
            return 3
        except CsdnError as error:
            print(f"保存失败：{error}")
            return 1

        print(f"文章 id {result.article_id}")
        try:
            detail = client.get_article(result.article_id)
        except CsdnError as error:
            print(f"读回失败（不代表没存上）：{error}")
            return 1

        status = detail.get("status")
        print(f"读回   标题={detail.get('title')!r} 状态={DRAFT_STATE.get(status, status)}")
        print(f"链接   https://editor.csdn.net/md/?articleId={result.article_id}")
        if not args.publish:
            print("下一步 打开链接确认公式渲染，再在创作中心点发布")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

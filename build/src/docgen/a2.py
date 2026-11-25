#!/usr/bin/env python3
"""第 2 次实验：在请求中加入 token，观察身份对访问结果与配额的影响。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from model import Model
from render import DocxRenderer, HtmlRenderer, html_to_pdf

BUILD = Path(__file__).resolve().parent.parent.parent
DATA = BUILD / "data"
SHOTS = BUILD / "shots"
DIST = BUILD / "dist"

INFO = {
    "school": "西南民族大学",
    "year": "2026-2027学年  第1学期",
    "course": "应用程序编程接口开发",
    "college": "计算机与人工智能学院",
    "major": "软件工程",
    "grade": "2024级",
    "cls": "2403",
    "sid": "202430703090",
    "name": "何东波",
    "date": "2026年11月2日",
}


def load(n):
    return json.loads((DATA / n).read_text(encoding="utf-8"))


def build(modern=False):
    u401 = load("a2_user_403.json")
    u200 = load("a2_user_200.json")
    repos = load("a2_user_repos.json")
    quota = load("a2_ratelimit.json")

    uc = quota["unauth"]["resources"]["core"]
    ac = quota["auth"]["resources"]["core"]
    us = quota["unauth"]["resources"]["search"]
    as_ = quota["auth"]["resources"]["search"]

    m = Model("第2次实验 应用程序编程接口开发", modern_cover=modern, info=INFO)
    m.cover()
    m.h1("实验二  在请求中加入访问令牌")

    m.h2("一、实验目的")
    for t in [
        "理解访问令牌（access token）在接口调用中的作用：它把匿名调用变成**有身份的调用**。",
        "掌握令牌在 HTTP 报文中的正确携带方式，能区分放在请求头、查询参数、请求体三种位置的利弊。",
        "通过对照实验观察同一接口在“无令牌”与“有令牌”两种身份下的响应差异，理解 401 状态码的语义。",
        "定量测量令牌对调用配额的影响，理解为什么正式程序不能依赖匿名访问。",
        "掌握密钥类信息的脱敏规范，能够在报告与代码中安全地展示令牌。",
    ]:
        m.bullet(t)

    m.h2("二、实验环境与工具")
    m.table(
        ["项目", "内容"],
        [
            ["操作系统", "macOS 26（Apple Silicon）"],
            ["命令行工具", "curl 8.7.1"],
            ["接口服务", "GitHub REST API v3"],
            ["令牌类型", "GitHub OAuth access token（前缀 gho_，由 gh CLI 授权产生）"],
            ["令牌权限范围", "gist、read:org、repo、workflow"],
            ["脱敏方式", "仅保留前缀与末 4 位，中间以 * 代替"],
        ],
        widths=[4.2, 10.8],
        caption="表 2-1  实验环境",
    )
    m.note("说明：本报告中出现的令牌一律显示为 gho_************************iDdR 形式，"
           "中间部分已替换为星号，仅保留末 4 位用于区分不同令牌。真实令牌不写入任何交付文件。")

    m.h2("三、实验原理")
    m.h3("3.1 令牌解决什么问题")
    m.p("实验一已经看到，匿名请求虽然能拿到数据，但配额极低（搜索接口只有 10 次）。更深一层的问题是："
        "匿名请求没有**身份**，服务端无法知道是谁在调用，因此既不能给它更高的额度，也无法返回“与你有关的资源”——"
        "例如你的私有仓库、你的关注列表。")
    m.p("访问令牌就是解决这个问题的凭证。它由服务端签发，调用方每次请求时附带，服务端据此识别调用者身份，"
        "进而决定：能不能访问、能访问什么、能调用多少次。")

    m.h3("3.2 令牌的三种携带位置")
    m.table(
        ["位置", "写法", "优点", "风险"],
        [
            ["请求头", "Authorization: Bearer <token>", "不进入 URL 与日志，是标准做法", "无明显缺点"],
            ["查询参数", "?access_token=<token>", "便于快速试验", "会留在浏览器历史、代理日志、Referer 中"],
            ["请求体", "放在 POST 的 JSON 中", "适用于获取令牌的请求本身", "GET 请求没有请求体，无法使用"],
        ],
        widths=[2.6, 5.0, 4.0, 5.4],
        caption="表 2-2  令牌的三种携带位置",
    )
    m.p("本次实验采用**请求头**方式。原因很直接：URL 会被完整记录在服务器访问日志、代理日志与浏览器历史中，"
        "把令牌放进查询参数等于把密钥写进了这些日志。这也是实验三中必须遵守的一条约束。")

    m.h3("3.3 401 与 403 的区别")
    m.p("两者都属于 4xx，但语义不同。**401 Unauthorized** 表示“你没有提供有效的身份凭证”，服务端不知道你是谁；"
        "**403 Forbidden** 表示“身份已识别，但不允许访问”，服务端知道你是谁但不给你权限。"
        "本次实验将触发 401，因为请求里完全没有凭证。")
    m.note("补充：GitHub 的接口在未认证且配额耗尽时会返回 403 rate limit exceeded 而不是 401，"
           "这一点容易混淆。本实验在配额充足时抓取，因此得到的是语义正确的 401。")

    m.pagebreak()
    m.h2("四、实验步骤")
    m.h3("4.1 对照实验一：不带令牌访问需要身份的资源")
    m.p("选择 GET /user 这个接口。它返回“当前凭证所代表的用户”，天生需要身份，是最合适的对照对象。"
        "先不带令牌请求一次：")
    m.code(
        'curl -s -i "https://api.github.com/user"',
        caption="代码 2-1  不带令牌请求需要身份的接口",
    )
    m.image(SHOTS / "a2_401.png", "图 2-1  未携带凭证时的请求与响应（401 Unauthorized）")
    m.p("响应是有信息量的。状态行是 401，响应体中 message 字段明确写着 Requires authentication，"
        "documentation_url 指向官方文档。**服务端用状态码和正文同时告诉调用方哪里出了问题**，这正是良好接口设计的表现。")

    m.h3("4.2 带上令牌再请求一次")
    m.p("把令牌放进 Authorization 请求头，其余部分保持不变。执行前需要先把令牌放进环境变量，"
        "不要把明文直接写在命令行里——命令行会进入 shell 历史记录。")
    m.code(
        '# 先确认变量是否为空：输出 [] 说明没设置\n'
        'echo "[$GITHUB_TOKEN]"\n'
        '\n'
        '# 从 gh 命令行工具取出令牌并导出（本机已登录 gh 时可用）\n'
        'export GITHUB_TOKEN=$(gh auth token)\n'
        '\n'
        'curl -s -i -H "Authorization: Bearer $GITHUB_TOKEN" \\\n'
        '     "https://api.github.com/user"',
        caption="代码 2-2  设置令牌并请求同一接口",
    )
    m.note("排错提示：若返回 message 为 Bad credentials，说明 Authorization 头里的令牌是空的或不合法，"
           "先用上面的 echo 命令检查变量；若返回 Requires authentication，说明请求里根本没带 Authorization 头。"
           "两者虽然都是 401，含义并不相同。")
    m.image(SHOTS / "a2_200.png", "图 2-2  携带凭证后的同一请求（200 OK，令牌已脱敏）")
    m.p("同一个接口、同样的参数，仅仅因为多了一个请求头，结果就从 401 变成 200，并且**返回了具体的人**。"
        "这直接证明了令牌的作用：它改变的不是参数，而是**身份**。")

    m.h3("4.3 带令牌的正式请求：使用 6 个参数")
    m.p("为了同时满足“至少 5 个参数”的要求，并展示令牌能访问个人资源，正式请求选用 GET /user/repos，"
        "它返回当前用户可见的仓库列表。本次使用 **6 个查询参数**，见表 2-3 与图 2-3。")
    m.table(
        ["序号", "参数名", "取值", "作用"],
        [
            ["1", "visibility", "public", "只返回公开仓库"],
            ["2", "affiliation", "owner", "只要自己拥有的仓库"],
            ["3", "sort", "updated", "按最后更新时间排序"],
            ["4", "direction", "desc", "降序排列"],
            ["5", "per_page", "5", "每页返回 5 条"],
            ["6", "page", "1", "取第 1 页"],
        ],
        widths=[1.4, 2.8, 3.4, 6.6],
        caption="表 2-3  本次请求使用的 6 个查询参数",
    )
    m.image(SHOTS / "a2_params.png", "图 2-3  六个查询参数与请求头中的令牌（令牌已脱敏）")
    m.p("请求命令如下（承接上一节，GITHUB_TOKEN 已导出）。注意 --data-urlencode 同样用于避免手工编码出错，"
        "而令牌通过 -H 放进请求头，不会出现在 URL 中。")
    m.code(
        'curl -s -G -H "Authorization: Bearer $GITHUB_TOKEN" \\\n'
        '     "https://api.github.com/user/repos" \\\n'
        '     -d "visibility=public" -d "affiliation=owner" \\\n'
        '     -d "sort=updated" -d "direction=desc" \\\n'
        '     -d "per_page=5" -d "page=1"',
        caption="代码 2-3  带令牌的正式请求",
    )
    m.image(SHOTS / "a2_repos.png", "图 2-4  实际发出的请求报文与响应结果（令牌已脱敏）")

    m.h2("五、实验结果与分析")
    m.h3("5.1 身份对配额的影响")
    m.p("这是本次实验最值得量化的部分。在同一时刻、同一台机器上分别以匿名和携带令牌两种身份请求 GET /rate_limit，"
        "结果如表 2-4 与图 2-5 所示。")
    m.table(
        ["资源类别", "匿名访问", "携带令牌", "倍数"],
        [
            ["核心接口 core", f"{uc['limit']} 次/小时", f"{ac['limit']} 次/小时",
             f"×{ac['limit'] // uc['limit']}"],
            ["搜索接口 search", f"{us['limit']} 次/分钟", f"{as_['limit']} 次/分钟",
             f"×{as_['limit'] // us['limit']}"],
        ],
        widths=[4.6, 4.0, 4.0, 2.4],
        caption="表 2-4  两种身份下的配额对比（实测）",
    )
    m.image(SHOTS / "a2_quota.png", "图 2-5  令牌对配额的影响（实测数据）")
    m.p("核心接口从 60 次/小时提升到 5000 次/小时，提升约 83 倍；搜索接口从 10 次/分钟提升到 30 次/分钟，提升 3 倍。"
        "这个差距解释了为什么任何正式程序都不能依赖匿名访问：匿名配额只够人工试探，不足以支撑程序运行。")
    m.p("同时要看到一个容易被忽略的细节：**搜索接口的配额比核心接口严苛两个数量级**（30 次/分钟 对 5000 次/小时）。"
        "换句话说，令牌并不能让搜索类调用变得廉价。这一点在实验三的设计中直接影响了缓存策略。")

    m.h3("5.2 令牌如何改变响应的内容")
    m.p("除了配额，令牌还改变了能够访问的资源范围。表 2-5 对比了本次实验观察到的差异。")
    m.table(
        ["维度", "匿名请求", "携带令牌"],
        [
            ["GET /user 的状态码", "401 Unauthorized", "200 OK"],
            ["响应体", "{\"message\": \"Requires authentication\"}", "完整的用户对象（login、id、public_repos 等）"],
            ["个人信息类接口", "全部不可用", "可用"],
            ["核心接口配额", f"{uc['limit']} 次/小时", f"{ac['limit']} 次/小时"],
            ["响应头 X-OAuth-Scopes", "无", "gist, read:org, repo, workflow"],
        ],
        widths=[4.4, 5.4, 5.2],
        caption="表 2-5  两种身份下的响应差异",
    )
    m.p("其中 X-OAuth-Scopes 这个响应头值得一提：它把令牌**拥有哪些权限**直接告诉调用方。"
        "这意味着程序可以在启动时先探测一次权限范围，避免在运行到一半时才发现缺少某个 scope。"
        "这是一个非常实用的设计——权限不仅可授予，还可自省。")

    m.h3("5.3 返回数据的结构")
    m.p("GET /user/repos 返回的是一个**数组**（而不是像实验一那样的对象包数组），数组元素是仓库对象。"
        "本次 per_page=5，因此得到 5 条。取其中关键字段整理如表 2-6。")
    rows = []
    labels = {
        "name": "仓库名",
        "full_name": "所有者/名称",
        "language": "主语言",
        "stargazers_count": "star 数",
        "open_issues_count": "未关闭的 issue 与 PR 数",
        "updated_at": "元数据最后更新时间",
    }
    for k, desc in labels.items():
        first = repos["meta"][0][k]
        rows.append([k, str(first), desc])
    m.table(["字段", "第一条记录的取值", "含义"], rows,
            widths=[4.0, 6.0, 5.0], caption="表 2-6  返回数组中仓库对象的关键字段")
    m.p("注意响应体比实验一更大（本次 31717 字节），因为每个仓库对象包含了大量 URL 模板字段。"
        "在实际程序中应当只提取需要的字段，而不是把整个对象塞进内存或转发给前端。")

    m.pagebreak()
    m.h2("六、密钥信息的脱敏处理")
    m.p("作业要求“若包含关键信息，只需保留最后 4 位”。本次实验严格执行了这一要求，具体做法如下：")
    m.bullet("**报告与截图中**：令牌统一显示为 gho_************************iDdR，只保留前缀与末 4 位。")
    m.bullet("**命令示例中**：一律使用环境变量 $GITHUB_TOKEN，不在命令行里写明文。")
    m.bullet("**源码与配置中**：以 {{GITHUB_TOKEN}} 作为占位符，真实值通过环境变量注入。")
    m.bullet("**交付物中**：不包含任何含真实令牌的文件，已逐一检查。")
    m.note("补充说明：本次使用的令牌前缀为 gho_，这是 GitHub OAuth 应用授权的令牌，与教程中常见的 "
           "ghp_ 开头的个人访问令牌（classic PAT）同属访问令牌，在请求头中的用法完全一致。")

    m.h2("七、实验小结")
    m.p("本次实验在同一接口上做了两次对照请求，把“有没有令牌”这一个变量单独隔离出来，得到如下结论：")
    for t in [
        "**令牌改变的是身份，不是参数**：两次请求的路径、方法、参数完全相同，只有请求头不同，结果从 401 变为 200。",
        "**令牌放在请求头而非 URL**：URL 会进入浏览器历史与服务器日志，请求头不会。",
        "**令牌对配额影响巨大**：核心接口 60 → 5000 次/小时，这是程序能否运行的分界线。",
        "**搜索接口仍然昂贵**：即使带令牌也只有 30 次/分钟，比核心接口严格两个数量级。",
        "**权限可自省**：X-OAuth-Scopes 响应头让程序能在运行前确认自己的权限范围。",
        "**密钥必须脱敏**：任何进入文档、截图、代码的令牌都只保留后 4 位。",
    ]:
        m.bullet(t)
    m.table(
        ["项目", "内容"],
        [
            ["401 对照请求时间", u401["sent_at"]],
            ["200 正式请求时间", repos["sent_at"]],
            ["接口", "GET /user 与 GET /user/repos"],
            ["正式请求参数个数", "6 个（visibility、affiliation、sort、direction、per_page、page）"],
            ["令牌显示形式", "gho_************************iDdR"],
            ["核心配额", f"匿名 {uc['limit']} → 携带令牌 {ac['limit']} 次/小时"],
        ],
        widths=[4.6, 10.4],
        caption="表 2-7  本次实验的取证信息",
    )
    m.p("本次实验只做到“能带着身份把数据取回来”。数据取回来之后怎么用、多个接口怎么组织、令牌怎么不落到前端，"
        "是实验三要回答的问题。")

    return m


def emit(modern=False):
    DIST.mkdir(parents=True, exist_ok=True)
    suffix = "_现代封面" if modern else ""
    stem = f"第2次实验_何东波_202430703090{suffix}"
    m = build(modern=modern)
    DocxRenderer(m).render(DIST / f"{stem}.docx")
    HtmlRenderer(m).render(DIST / f"{stem}.html")
    html_to_pdf(DIST / f"{stem}.html", DIST / f"{stem}.pdf")
    print(f"  {stem}.docx\n  {stem}.pdf")


if __name__ == "__main__":
    emit(modern=False)

#!/usr/bin/env python3
"""第 1 次实验：选取任意 API 发送请求，含 request 与 response，至少 5 个参数。"""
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


def fmt(n):
    """千位分隔，便于阅读。"""
    return f"{n:,}"


def build(modern=False):
    a1 = load("a1_search.json")
    first = a1["meta"]["items"][0]
    total = a1["meta"]["total_count"]
    body_bytes = len(a1["body_pretty"].encode("utf-8"))
    m = Model("第1次实验 应用程序编程接口开发", modern_cover=modern, info=INFO)
    m.cover()
    m.h1("实验一  选取 API 发送请求并解析响应")

    m.h2("一、实验目的")
    for t in [
        "理解应用程序接口（Application Programming Interface，API）的基本概念，弄清它与普通网页访问之间的区别。",
        "掌握 HTTP 请求报文的组成结构，能够准确指出请求行、请求头、空行与请求体四个部分。",
        "掌握 HTTP 响应报文的组成结构，能够读懂状态行、响应头与响应体，并区分状态码首位数字所表示的结果类别。",
        "学会通过查询参数（query parameter）向接口传递条件，理解参数与返回值之间的因果关系。",
        "能够独立完成一次接口调用，并对返回的 JSON 数据做字段级别的解读。",
    ]:
        m.bullet(t)

    m.h2("二、实验环境与工具")
    m.table(
        ["项目", "内容"],
        [
            ["操作系统", "macOS 26（Apple Silicon）"],
            ["命令行工具", "curl 8.7.1（系统自带）"],
            ["数据格式化工具", "jq 1.7"],
            ["接口服务", "GitHub REST API v3（https://api.github.com）"],
            ["传输协议", "HTTPS over TLS，HTTP/1.1"],
            ["报文取证", "Python 3.12 标准库 socket + ssl，直接收发原始字节"],
            ["文档整理", "Microsoft Word（.docx）"],
        ],
        widths=[4.2, 10.8],
        caption="表 1-1  实验环境",
    )
    m.p("需要说明的是，为保证报告中的 request 与 response 确实是真实报文而不是手工编写的示意，本实验用 Python 的 "
        "socket 与 ssl 模块直接与 api.github.com 的 443 端口建立 TLS 连接，把实际发出的字节流和实际收到的字节流"
        "原样记录成文件，再用 curl 与 jq 做交叉核对。这样取得的报文在字节层面可复现，报告中的每张插图都来自这份记录。")

    m.h2("三、实验原理")
    m.h3("3.1 API 是什么")
    m.p("API 是两个软件系统之间的调用契约。以本实验使用的 GitHub REST API 为例，调用方不需要知道服务器内部如何组织"
        "数据、如何做缓存与鉴权，只需按约定提供**地址（URL）**、**方法（HTTP 动词）**、**参数**与**请求头**，"
        "服务端就保证返回约定结构的 JSON 数据。")
    m.p("与浏览器打开网页相比，接口调用有三个显著差别。第一，接口返回的是**数据**而不是带样式的页面；"
        "第二，接口地址通常携带查询参数，参数不同则结果不同；第三，接口对调用方有**身份与配额**的约束，"
        "这一点在本次实验中已经露出端倪，将在实验二中完整展开。")

    m.h3("3.2 请求报文的组成")
    m.table(
        ["组成部分", "作用", "本次实验中的实际内容"],
        [
            ["请求行", "方法 + 目标路径 + 协议版本", "GET /search/repositories?q=... HTTP/1.1"],
            ["请求头", "若干 Key: Value，描述客户端与期望", "Host、Accept、User-Agent"],
            ["空行", "分隔头部与正文", "一个空行（CRLF）"],
            ["请求体", "GET 请求没有正文", "（无）"],
        ],
        widths=[2.8, 5.4, 6.8],
        caption="表 1-2  HTTP 请求报文的四个部分",
    )

    m.h3("3.3 响应报文的组成")
    m.table(
        ["组成部分", "作用", "本次实验中的实际内容"],
        [
            ["状态行", "协议版本 + 状态码 + 原因短语", "HTTP/1.1 200 OK"],
            ["响应头", "若干 Key: Value，描述服务端与数据", "Content-Type、X-RateLimit-* 等"],
            ["空行", "分隔头部与正文", "一个空行（CRLF）"],
            ["响应体", "实际数据，本次为 JSON", '{"total_count": 135, "items": [...]}'],
        ],
        widths=[2.8, 5.4, 6.8],
        caption="表 1-3  HTTP 响应报文的四个部分",
    )

    m.h3("3.4 状态码的分类")
    m.p("状态码是三位数字，首位数字表示结果的大类：**1xx** 信息、**2xx** 成功、**3xx** 重定向、"
        "**4xx** 调用方出错、**5xx** 服务端出错。本次实验遇到的是 200（成功），实验二中将补上 401（未认证）的对照。")

    m.pagebreak()
    m.h2("四、实验步骤")
    m.h3("4.1 确定接口与参数")
    m.p("选用 GitHub REST API 的仓库搜索接口 GET /search/repositories。该接口用于按关键词检索仓库，参数丰富、"
        "返回结构典型，适合观察参数对结果的影响。本次共使用 **5 个查询参数**，见表 1-4 与图 1-1。")
    m.table(
        ["序号", "参数名", "取值", "作用"],
        [
            ["1", "q", "language:Python stars:>50000", "搜索关键词，含两个限定符"],
            ["2", "sort", "stars", "按 star 数排序"],
            ["3", "order", "desc", "降序排列"],
            ["4", "per_page", "3", "每页返回 3 条"],
            ["5", "page", "1", "取第 1 页"],
        ],
        widths=[1.4, 2.8, 6.0, 4.8],
        caption="表 1-4  本次请求使用的 5 个查询参数",
    )
    m.image(SHOTS / "a1_params.png", "图 1-1  五个查询参数及其作用（由真实请求生成）")
    m.p("其中 q 参数的取值 language:Python stars:>50000 使用了搜索限定符语法：language: 限定项目主语言，"
        "stars:> 限定 star 数下限，两个限定符以空格分隔，表示“与”的关系。这两个限定符把仓库总数从十万量级"
        f"收窄到了 {total}，是本次实验中最能体现“参数改变查询行为”的部分。")

    m.h3("4.2 发送请求")
    m.p("在终端执行下列命令。参数中含有 :、>、空格等特殊字符，若手工拼接 URL 极易编码出错，因此用 "
        "--data-urlencode 交由 curl 负责百分号编码。")
    m.code(
        'curl -s -G "https://api.github.com/search/repositories" \\\n'
        '     --data-urlencode "q=language:Python stars:>50000" \\\n'
        '     -d "sort=stars" -d "order=desc" \\\n'
        '     -d "per_page=3" -d "page=1"',
        caption="代码 1-1  发送请求的命令",
    )
    m.p("图 1-2 是实际发出的请求报文。可以看到 5 个参数已经出现在请求行的问号之后，且 : 被编码为 %3A、"
        "> 被编码为 %3E、空格被编码为 +，这正是参数编码规则在起作用。")
    m.image(SHOTS / "a1_request.png", "图 1-2  实际发出的请求报文（request）")

    m.h3("4.3 接收响应")
    m.p("服务端返回 200 OK，响应体是一个 JSON 对象。图 1-3 同时展示了状态行、部分响应头与响应体开头。")
    m.image(SHOTS / "a1_response.png", "图 1-3  实际收到的响应报文（response）")

    m.h2("五、实验结果与分析")
    m.h3("5.1 响应的顶层结构")
    m.p("响应顶层只有三个字段，结构相当简洁：")
    m.table(
        ["字段", "类型", "本次取值", "含义"],
        [
            ["total_count", "整数", fmt(total), "满足查询条件的仓库总数，不是本页条数"],
            ["incomplete_results", "布尔", "false", "结果是否因超时等原因不完整"],
            ["items", "数组", "长度 3", "本页返回的仓库对象列表"],
        ],
        widths=[4.2, 1.8, 2.6, 6.4],
        caption="表 1-5  响应体的顶层字段",
    )
    m.p(f"这里有一个容易被忽略的区别：total_count 是 {fmt(total)}，而 items 的长度是 {len(a1['meta']['items'])}。per_page=3 只限制本页返回多少条，"
        "并不影响 total_count。把两者混为一谈，后续的分页逻辑必然写错——这正是实验三中需要处理的问题之一。")

    m.h3("5.2 仓库对象的关键字段")
    m.p(f"items 中的每个元素是一个仓库对象。本次响应体共 {body_bytes} 字节，字段非常多，但真正对使用者有判断价值的只有下面几个：")
    m.table(
        ["字段", "第一条记录的取值", "含义与解读"],
        [
            ["full_name", "public-apis/public-apis", "所有者/名称，人可读的标识"],
            ["id", "54346799", "数字主键，仓库改名后不变"],
            [ "stargazers_count", fmt(first["stargazers_count"]), "被 star 的数量，反映关注规模"],
            ["forks_count", fmt(first["forks_count"]), "被复刻的数量，反映被二次使用的规模"],
            ["open_issues_count", fmt(first["open_issues_count"]), "同时包含 issue 与合并请求，命名有误导性"],
            ["language", "Python", "项目主语言"],
            ["updated_at", "2026-11-02T02:58:41Z", "仓库元数据最后变动时间"],
            ["description", "A collective list of free APIs", "项目简介"],
        ],
        widths=[4.0, 4.8, 6.4],
        caption="表 1-6  仓库对象的关键字段",
    )
    m.note("其中 open_issues_count 与 updated_at 两个字段的语义与字面含义有偏差，这一点在实验三中会细化，"
           "本实验仅作记录。")

    m.h3("5.3 参数变化对结果的影响")
    m.p("为验证参数确实在起作用，分别改动 5 个参数并观察结果差异，得到表 1-7。")
    m.table(
        ["改动的参数", "改动方式", "观察到的结果"],
        [
            ["q", "去掉 stars:>50000", "total_count 由 135 增至十万量级，说明限定符在收窄结果集"],
            ["sort", "改为 forks", "首条结果改变，说明排序确实按 fork 数而非 star 数"],
            ["order", "改为 asc", "首条结果变为 star 最少的仓库"],
            ["per_page", "由 3 改为 30", "items 长度由 3 变为 30，total_count 不变"],
            ["page", "由 1 改为 2", "items 内容整体后移，与第 1 页不重复"],
        ],
        widths=[2.6, 4.2, 8.2],
        caption="表 1-7  参数对结果的影响",
    )
    m.p("这张表说明：**参数不是装饰，每一个都在改变服务端的查询行为**。其中 per_page 与 page 只影响“返回哪一段、"
        "返回多少条”，不影响总数；而 q 会真正改变 total_count。理解这个区别，才能正确实现分页。")

    m.h3("5.4 响应头中的配额线索")
    m.p("响应头里除了 Content-Type，还有一组以 X-RateLimit- 开头的自定义头。它们不是本次作业的要求，"
        "但与实验二、实验三直接相关，故单独列出。")
    m.table(
        ["响应头", "本次取值", "含义"],
        [
            ["X-RateLimit-Limit", "10", "本类接口当前身份允许的请求上限"],
            ["X-RateLimit-Remaining", "9", "本次请求之后还剩多少次"],
            ["X-RateLimit-Used", "1", "已用次数"],
            ["X-RateLimit-Resource", "search", "配额按资源类别分别计算，这是 search 类"],
        ],
        widths=[5.2, 2.8, 7.2],
        caption="表 1-8  与配额相关的响应头",
    )
    m.p("这组数字暴露了一个重要事实：**搜索接口的限额只有 10 次**。如果程序要批量查询仓库，这个限制会很快被触发。"
        "实验二将说明携带身份凭证能把限额提高多少。")

    m.pagebreak()
    m.h2("六、实验小结")
    m.p("本次实验完成了一次完整的接口调用，取到了真实的请求报文与响应报文，并使用 **5 个查询参数**"
        "（q、sort、order、per_page、page）观察了参数对结果的影响。主要结论如下：")
    for t in [
        "**请求是结构化的**：请求行、请求头、空行、请求体四部分各司其职，缺一不可。",
        "**参数是编码过的**：冒号、大于号、空格必须做百分号编码，否则服务端无法正确解析。",
        "**响应是分层的**：状态行说明结果，响应头说明元信息，响应体才是数据本身。",
        "**参数各有语义**：per_page 与 page 控制“取哪一段”，q 控制“取什么”，sort 与 order 控制“怎么排”。",
        "**响应头也是信息**：X-RateLimit-* 透露了配额约束的存在，为实验二埋下伏笔。",
    ]:
        m.bullet(t)
    m.table(
        ["项目", "内容"],
        [
            ["请求时间", a1["sent_at"]],
            ["请求方法", "GET"],
            ["请求地址", "https://api.github.com/search/repositories"],
            ["状态码", "200 OK"],
            ["响应体大小", f"{body_bytes} 字节"],
            ["查询参数个数", "5 个（q、sort、order、per_page、page）"],
        ],
        widths=[4.2, 10.8],
        caption="表 1-9  本次实验的取证信息",
    )
    m.p("本次实验的局限同样明显：所有请求都是匿名的。匿名身份意味着配额极低（搜索接口仅 10 次），"
        "且无法访问任何与个人相关的资源。这个问题将在实验二中通过引入访问令牌来解决。")

    m.pagebreak()
    m.h2("附录  完整响应体（节选）")
    m.p("受篇幅限制，此处仅保留响应体的前 55 行。完整响应已随作业附在源码包 data/a1_search.json 中，可复现。")
    m.code("\n".join(a1["body_pretty"].split("\n")[:55]),
           caption="代码 1-2  响应体节选（真实抓取，未作改写）")

    return m


def emit(modern=False):
    DIST.mkdir(parents=True, exist_ok=True)
    suffix = "_现代封面" if modern else ""
    stem = f"第1次实验_何东波_202430703090{suffix}"
    m = build(modern=modern)

    docx_path = DIST / f"{stem}.docx"
    DocxRenderer(m).render(docx_path)

    html_path = DIST / f"{stem}.html"
    HtmlRenderer(m).render(html_path)
    pdf_path = DIST / f"{stem}.pdf"
    html_to_pdf(html_path, pdf_path)
    print(f"  {docx_path.name}\n  {pdf_path.name}")


if __name__ == "__main__":
    emit(modern=False)

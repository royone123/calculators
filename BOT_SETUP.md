# RHTKSW Tools 每日文章系统 v2（GLM-4-Flash + GitHub Actions + GitHub Pages）

站点：https://rhtksw.com ｜ 仓库：`royone123/calculators`（分支 `main`，Pages 从仓库根目录发布）
产物：每天北京时间 **08:31** 自动生成 1 篇全英文指南，直接 commit + push 到 `main`，Pages 自动重新构建。

---

## 1. 这套东西和旧版的区别

| 项目 | 旧版 | 现在 |
|---|---|---|
| 运行位置 | 你的服务器 / 宝塔 cron | GitHub Actions（不依赖你的电脑） |
| 密钥 | `config.json` 明文（有被 `git add .` 提交的风险） | 仓库 Secret `ZHIPU_API_KEY`，代码里只读环境变量 |
| 模型 | `qwen-plus`（OpenAI 兼容） | `glm-4-flash`（智谱 v4 接口） |
| 生成方式 | 一次调用吐整篇 JSON | 大纲 1 次 + 每节 1 次，逐段校验，单段失败只重跑该段 |
| 所有金额/费率 | 模型自由生成（会编） | 脚本按 `bot/facts_2026.json` 本地算，模型碰不到费率 |
| 表格 | 模型写 HTML 表格 | 费率和算例表格由脚本渲染，数字不可能漂移 |
| 选题 | 15 条用完即停（静默退出） | 45 条队列 + 关键词矩阵自动扩展，不会断更 |
| 站点文件 | sitemap 硬编码重写（会吞掉其他页面） | 增量合并 + `lastmod`；新增 `llms.txt`、`feed.xml`、分类聚合页、归档页 |
| 内链 | 无 | 每篇 4 条相关指南 + 分类页 + 面包屑 + 面包屑结构化数据 |
| 质量闸门 | 无 | 字数、结构、AI 味词、费率越界、重复度，不达标不发布 |

---

## 2. 目录结构（复制到仓库根目录后的样子）

```
你的仓库根目录/
├── .github/workflows/daily-guide.yml   # 每天 08:31 触发
├── bot/
│   ├── generate_daily_post.py          # 主程序（纯标准库，无依赖）
│   ├── facts_2026.json                 # 费率底稿：唯一可信数字来源
│   ├── topics.csv                      # 选题队列（45 条，可继续追加）
│   └── published_history.json          # 已发布记录（必须提交进仓库）
├── guides/                              # 程序自动生成
│   ├── index.html                       # 指南首页（最新 12 篇 + 分类入口）
│   ├── archive/index.html               # 按月归档
│   ├── category/<分类>/index.html       # 分类聚合页
│   └── <slug>/index.html                # 每篇文章
├── sitemap.xml  llms.txt  feed.xml  robots.txt   # 程序自动维护
└── .gitignore
```

---

## 3. 首次上线（5 步）

### 第 1 步：把文件放进仓库

本文件所在目录（`deploy/`）里的所有内容，原样复制到仓库根目录：

- `.github/workflows/daily-guide.yml`
- `bot/`（整个文件夹）
- `.gitignore`
- 本文件重命名为 `BOT_SETUP.md` 放根目录（避免覆盖仓库已有的 `README.md`）

两种做法任选：

1. **GitHub 网页上传**：仓库首页 → `Add file` → `Upload files`，把 `bot` 文件夹和 `.github` 文件夹拖进去 → Commit。`.gitignore` 用 `Add file` → `Create new file`，文件名填 `.gitignore`，粘贴内容。
2. **本地 clone 后复制**（命令更省事，需要已装 git）：
   ```powershell
   cd C:\Users\23254\Downloads
   git clone https://github.com/royone123/calculators.git
   # 把 deploy\ 里的内容复制进 calculators\，然后
   cd calculators
   git add .github bot .gitignore
   git commit -m "chore: add daily guide bot"
   git push
   ```

### 第 2 步：加 API Key（Secret）

仓库 → `Settings` → `Secrets and variables` → `Actions` → `New repository secret`

- Name: `ZHIPU_API_KEY`
- Value: 你的智谱 API Key（`open.bigmodel.cn` → 个人中心 → API Keys）

### 第 3 步：先跑一次“预览”（不调模型、不提交）

仓库 → `Actions` → 左侧 `Daily guide` → `Run workflow`：

- `mock` 勾上 **true**
- 其它留空 → Run

跑完在 `Summary` 页下载 `guide-preview` 产物，打开 `guides/<slug>/index.html` 看版式。
这一步只写本地工作区、**不会 push**（程序里对 mock 强制关闭推送）。

### 第 4 步：核对费率底稿（**唯一需要你人工判断的一步**）

编辑 `bot/facts_2026.json`，把每个数字对着官方页面核一遍：

- 每条待核项和官方链接都在文件里的 `review_checklist` 字段，也可以在本地跑：
  ```powershell
  python bot\generate_daily_post.py --check-facts
  ```
- 核完把文件顶部的 `"verified": false` 改成 `true`。

**为什么必须做**：文章里的佣金、手续费、月费全部来自这个文件，改一个数字，所有文章和算例同步变。没核完之前，页面顶部会显示一条“数据待复核”的提示条，这是有意的——财务类内容写错比不写伤害大。

### 第 5 步：真跑一次

`Actions` → `Daily guide` → `Run workflow`，**不要**勾 mock → Run。

成功后检查：

- https://rhtksw.com/guides/ 能打开
- 新文章 URL 在 `sitemap.xml` 里
- https://rhtksw.com/llms.txt 可访问

之后每天 08:31（北京时间）自动跑，无需人工。

### 补一步：给老页面加 Guides 入口（重要）

现在首页和 3 个计算器页的导航里没有 Guides 链接，新页面会变成“孤儿页”，收录慢。
把这行加进这 4 个文件的 `<nav class="nav-links">` 里，位置放在 `Stripe vs PayPal` 后面：

```html
        <a href="/guides/">Guides</a>
```

涉及文件：`index.html`、`tiktok-shop-fee-calculator/index.html`、`shopify-profit-margin-calculator/index.html`、`stripe-vs-paypal-fee-calculator/index.html`。

---

## 4. 日常运维

### 改模型 / 加兜底模型

- 默认 `glm-4-flash`，可在仓库 `Settings → Variables` 建 `GLM_MODEL` 覆盖，不用改代码。
- **建议**：免费档偶尔会因为内容审核或限流失败。建一个变量 `GLM_FALLBACK_MODELS` = `glm-4.5-flash`，主模型失败 4 次后自动换它重试，断更概率显著下降。不建也能跑，只是偶尔会当天没有文章。

### 回补历史文章 / 重写某篇

`Run workflow` 时填参数：

- `date` = `2026-12-01`：把发布日期写成指定日期（用于补更）
- `slug` = `shopify-basic-vs-grow-vs-advanced-fee-breakeven`：只做这一篇
- `force` = true：已存在也重写

### 加选题

编辑 `bot/topics.csv`，一行一条，7 列格式照抄：

```
slug,keyword,title,tool_slug,tool_name,market,category
```

`tool_slug` 必须是 `/tiktok-shop-fee-calculator/`、`/shopify-profit-margin-calculator/`、`/stripe-vs-paypal-fee-calculator/` 三者之一（决定用哪套费率和算例）。
队列跑完后，程序会自动用“平台 × 价格档 × 角度”的矩阵生成 90 条长尾选题继续跑，不会停更。标题重复度超过 0.8 会自动跳过。

### 本地调试（可选）

```powershell
$env:ZHIPU_API_KEY = "你的key"
cd C:\path\to\calculators
python bot\generate_daily_post.py --no-push --mock       # 只渲染样本页
python bot\generate_daily_post.py --dry-run --no-push    # 真调模型但不写文件
python bot\generate_daily_post.py --no-push              # 真生成，写文件不提交
```

---

## 5. 常见故障

| 现象 | 原因 | 处理 |
|---|---|---|
| `HTTP 429` / `1302` | 免费档并发/限流 | 程序已自动退避重试 4 次；仍失败就配 `GLM_FALLBACK_MODELS` |
| `model did not return valid JSON` | 小模型 JSON 不稳 | 已带“回喂纠正”重试；连续失败会终止且**不发布**，不会推垃圾页 |
| `gate: banned phrase` | 出现 AI 套话 | 已在 system prompt 禁止；重试仍命中则当天不出稿，属预期保护 |
| Actions 没在 08:31 触发 | GitHub 定时任务有排队延迟 | 正常，通常 1–15 分钟内启动；要准点就改 cron 提前 |
| 推送失败 `403` | 仓库 Settings → Actions → Workflow permissions 不是 Read and write | 改成 **Read and write** 再重跑 |
| 页面 404 但 commit 成功 | Pages 构建有延迟（约 1 分钟） | 稍等；连续 404 检查 Pages 发布源是否为 `main` / root |

---

## 6. 设计上的几个关键决定（供你判断是否认同）

1. **模型不碰数字**。费率来自 `facts_2026.json`，算例由脚本计算并渲染成表格。文章正文只负责解释与判断。这样 GLM-4-Flash 的能力短板（精确算术、编造具体费率）不会变成站点上的错误。
2. **每节单独一次调用**。一次生成 1200 词 JSON 在小模型上截断率高；拆成 3–4 次 200 词，失败只重跑一节。
3. **不达标就不发布**。宁可当天没有新文章，也不推一篇没通过字数/结构/AI 味词检查的页面——AdSense 审核和 Google 的 helpful content 判断都不喜欢“看起来像自动生成”的批量页。
4. **sitemap 增量合并**。程序只增删 `/guides/` 下的 URL，其他页面原样保留，避免以后你手工加的页面被覆盖。
5. **`llms.txt` + `feed.xml` + 分类页**。前者给 AI 引擎（ChatGPT/Perplexity 抓取偏好）读，后两者给传统爬虫和订阅。

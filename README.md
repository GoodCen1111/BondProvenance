# BondProvenance

**代谢酶候选预测与已知反应查询平台** —— 输入一个分子结构，判断它作为底物（下游）或产物（上游）时可能参与反应的候选代谢酶，并展示数据库中已经收录的底物、产物与反应记录。

![平台工作流程](docs/images/flowchart.png)

## 功能

- **在线绘制结构式**：内置 JSME 编辑器，支持画板绘制、示例分子、SMILES 输入与双向同步
- **结构校验与预览**：RDKit 解析、规范化 SMILES，生成 2D 结构图，并计算分子式、分子量、LogP、TPSA、氢键供体/受体等描述符
- **双向候选酶排序**：切换“作为底物（下游）”或“作为产物（上游）”，输出 Top-K 候选代谢酶；每个条目包含排名、基因名与排序分
- **已知反应配对**：整合 Rhea/UniProt 与 P450Rdb 的已知酶–反应记录（当前 5,039 条，覆盖 870 个人源基因），显示底物 → 产物结构、辅因子、RHEA 编号与 PMID
- **酶信息弹窗**：点击“查看已知反应”，查看该酶收录的全部底物 → 产物记录，含查询分子的记录优先展示
- **结果导出**：JSON、CSV、结构图 SVG、结构图 PNG
- **Windows 桌面版**：双击 exe 即可运行，不需要安装 Python，不需要云服务器或联网

![输入界面](docs/images/input.png)

## 界面截图

| 上游预测结果 | 已知反应弹窗 |
| --- | --- |
| ![上游预测](docs/images/result-upstream.png) | ![已知反应弹窗](docs/images/enzyme-dialog.png) |

| 无直接配对记录时的页面 | 工作流程 |
| --- | --- |
| ![无配对记录](docs/images/result-no-match.png) | ![工作流程](docs/images/flowchart.png) |

## 下载

### Windows 桌面版（推荐）

到 [Releases](../../releases/latest) 下载 `BondProvenance_Windows_x64.zip`，解压后双击 `BondProvenance.exe` 即可。首次启动约 5–15 秒。

- 系统：Windows 10 / 11 x64
- 界面使用系统自带的 Microsoft Edge 应用窗口模式；没有 Edge 时会用默认浏览器打开
- 首次启动会在 `%LOCALAPPDATA%\BondProvenance\` 生成配置与 `desktop.log`
- 关闭窗口后，本地服务自动退出

> 注意：不要只复制 `BondProvenance.exe` 一个文件，需要保留同目录下的 `_internal` 文件夹。

## 从源码运行（Windows / Linux）

仓库内只包含源代码、知识库和前端静态资源；**模型权重和推理包不放在 Git 仓库中**，需要从 Releases 下载 `BondProvenance_Web_Deploy_20261223.tar.gz` 并解压到仓库根目录，使目录结构如下：

```text
BondProvenance/
├─ BondProvenance_Web/
├─ BondProvenance_Web_Bundle_20261222/   # 从 Releases 解压到这里
├─ BondProvenance_Desktop/
└─ docs/
```

### 1. 创建环境

推荐 Python 3.12 或 3.13（Linux 上需要 Python ≥ 3.12，Windows 建议 3.13）：

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate

# CPU 版 PyTorch
pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cpu
pip install -r BondProvenance_Web/requirements.txt
```

### 2. 启动本地 Web 服务

```bash
cd BondProvenance_Web
python -m uvicorn app:app --host 127.0.0.1 --port 8000 --workers 1
```

浏览器打开 <http://127.0.0.1:8000>。必须使用 `--workers 1`（模型常驻内存，多 worker 会重复占用内存）。

也可以直接运行 `start.ps1`（Windows PowerShell）。Linux 下可参考 `BondProvenance_Web/README.md` 配置 systemd 与 Nginx。

### 3. 重新构建 Windows 桌面版

需要先准备 CPU 版 PyTorch、`requirements.txt` 中的依赖和 PyInstaller，并保证 `BondProvenance_Web_Bundle_20261222` 位于仓库根目录：

```powershell
cd BondProvenance_Desktop
.\build_desktop.ps1
```

输出位于 `BondProvenance_Desktop\dist\BondProvenance\`。

## 目录结构

```text
BondProvenance_Web/                   Web 界面、FastAPI 后端、知识库索引与测试
  ├─ app.py                           后端接口（/api/render、/api/analyze、/api/enzyme_reactions 等）
  ├─ reaction_kb.py                   已知反应知识库查询与分组
  ├─ data/reaction_kb.json            已知反应知识库（5,039 条，870 个基因）
  ├─ static/                          极简前端（HTML / CSS / JS / JSME）
  ├─ tools/build_reaction_kb.py       从 Rhea/UniProt 与 P450Rdb 证据重建知识库
  └─ tests/test_api.py                接口测试（12 项）
BondProvenance_Desktop/               Windows 桌面版启动器与 PyInstaller 构建脚本
  ├─ src/desktop_main.py              启停本地 FastAPI 服务、打开 Edge 应用窗口
  ├─ assets/                          程序图标
  └─ build_desktop.ps1                打包脚本
docs/images/                          README 截图与流程图
```

## 工作方式

1. 用户输入结构式（画板或 SMILES），RDKit 完成合法性检查、规范化与 2D 结构渲染。
2. 输入分子和方向（`downstream` / `upstream`）送入多模型集成：ChemBERTa 类分子语言模型、字符级 1D-CNN 与 ESM 基因向量残差 MLP；每个视角取 4 个随机种子的平均，在 1,751 个人源基因词表上给出排序分。
3. 同时按 InChIKey 连接性层检索已知反应知识库，返回查询分子的已知配对以及每个候选酶的已知反应。
4. 页面以表格展示候选酶，并在有记录时显示配对结构；无直接配对时不显示占位框，只说明没有记录并列出候选酶信息。

### 已知反应知识库

- 当前版本：5,039 条“酶–反应”记录，覆盖 870 个人源基因
- 来源：Rhea / UniProt 人源审核记录（ECO:0000269 证据与 global strict equations）与 P450Rdb v2 人源配对记录
- 匹配方式：InChIKey 第一段（连接性层）；忽略立体化学与质子化差异
- 显示：主底物/产物用 RDKit 绘制结构，辅因子以文字标签列出

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 前端页面 |
| GET | `/health` | 模型与知识库状态 |
| POST | `/api/render` | 校验 SMILES、计算描述符、返回结构 SVG |
| POST | `/api/analyze` | 候选酶排序 + 已知反应配对 |
| GET | `/api/enzyme_reactions?gene=CYP3A4` | 某个酶的全部已知反应（支持分页） |
| POST | `/predict` | 与原推理包兼容的候选酶预测接口 |
| GET | `/docs` | FastAPI 自动接口文档 |

请求示例：

```bash
curl -X POST http://127.0.0.1:8000/api/analyze \
  -H "Content-Type: application/json" \
  -d '{"smiles":"CC12CCC3C(C1CCC2O)CCC4=CC(=O)CCC34C","role":"upstream","top_k":10}'
```

## 使用限制

- 排序分是加权后的未归一化对数分数，**越高表示在同一查询内越靠前**，不是概率，也不是实验或临床结论。
- 模型只使用分子结构和方向标记，未使用组织表达、辅因子浓度、动力学或抑制/诱导等信息。
- 输出词表固定为 1,751 个人源基因，词表外的基因不会出现。
- 项目文档报告的 3 折 connectivity 分组 OOF Hit@5 约 82.4%，仅代表特定划分下的估计；新骨架与稀有基因上的表现会明显更低。
- 已知反应知识库覆盖有限，未收录不代表该酶没有催化功能（例如 BCHE、PON1、NAT2 在当前知识库中没有记录）。
- 上游方向目前只查询已收录的反应配对，并不从头生成前体分子；若要预测未知前体，需要引入逆生物合成规则或反向反应模型。
- 仅供科研与教学使用；实验结论需要独立的酶学验证。

## 第三方组件与数据来源

- **JSME**：Bienfait B, Ertl P. *JSME: a free molecule editor in JavaScript.* J Cheminform, 2013, 5:24. BSD-3-Clause，许可文本见 `BondProvenance_Web/static/vendor/jsme/license.txt`。
- **RDKit**：开源的化学信息学工具包（BSD）。<https://www.rdkit.org/>
- **Rhea / UniProt / P450Rdb**：已知反应知识库的数据来源。公开再分发或商业使用前，请核对各数据库的许可与引用要求：
  - Rhea：<https://rhea-db.org/>
  - UniProt：<https://www.uniprot.org/>
  - P450Rdb v2：<http://www.cellknowledge.com.cn/p450rdb_v2/>
- **ChemBERTa**（arXiv:2010.09885）与 **ESM-2**（Science, 2023）为模型设计所参考的预训练表示；推理包中的权重文件与许可证以 Releases 中的推理包说明为准。

## 引用

如果你在论文或报告中使用了本工具，可以引用：

```text
BondProvenance: 代谢酶候选预测与已知反应查询平台. GitHub repository.
https://github.com/GoodCen1111/BondProvenance
```

## License

本仓库中的自有源代码采用 MIT License（见 `LICENSE`）；第三方组件、模型权重与数据库派生数据遵循各自的许可。

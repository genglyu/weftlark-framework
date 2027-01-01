# 给开发者和智能体的接口查询指南

[中文接入](framework.zh-CN.md) · [Quickstart](quickstart.md) · [AGENTS.md](../AGENTS.md) · [llms.txt](../llms.txt) · [OpenAPI 3.1](openapi.json)

**一个常见问题是设备已经回执，为什么织翎还不能确认任务完成？** 先让人和智能体读同一条轨迹，观察状态如何变化。想接入文档工具时，再选择静态 HTTP 目录。以下操作只读取公开协议资料。

## 本地查询

从框架根目录使用 Git 和 Python 3.10+。只有第一次取得协议子模块时需要网络。协议提交可用 `git -C protocol rev-parse HEAD` 记录。

```sh
git submodule update --init --recursive
python3 -B protocol/reference.py --operation ack
python3 -B protocol/reference.py --case C4-01
```

查询 `ack` 得到角色、字段和一份接受该事件的样例位置。位置中的 `step` 从 1 开始。打开 C4-01，顺着同一个委托看最后几步。

| 事件 | 谁提供 | 可以得出的结论 |
| --- | --- | --- |
| `commit` | 最终写入方 | 回放产生一次模拟写入 |
| `ack` | 设备 | 第 1 号指令收到回执，效果尚未证实 |
| `finish` | 技能 | 技能报完工，资源进入 `retiring` 阶段 |
| `verify` | 验收方 | 缺少观测证明，答复为 `missing_proof`，结果仍为 `unknown` |

用 `--case C1-01` 对比有独立效果记录的完整路径。用 `--case T-09` 定位角色出错的提交。用 `--case W-02` 检查异常输入。这里读取的是规范预期。要判断自己的适配器是否给出同样的答复，按[快速入门](quickstart.md)构建离线接收器再运行检查器。

## 按主题找文件

`python3 -B protocol/reference.py --topic use-v2` 返回 `document`、`assets`、`checks` 和 `related`。所有路径相对 `protocol/`。需要枚举时用 `--topics` 或读取 [topics.json](https://github.com/genglyu/weftlark-protocol/blob/main/reference/topics.json)。主题 ID 便于跨目录调整查询。扩展版本与依赖以正文为准。这里的主题查询只在本地提供，静态 OpenAPI 仍限于基础回放。

[扩展命名](naming.md)区分服务名、技能版本、设备实例与代码符号。[协议路径迁移说明](https://github.com/genglyu/weftlark-protocol/blob/main/CONTRIBUTING.md#路径迁移)列出旧路径读端需要改动的地方。

## 给智能体最少的输入

1. 用 [短索引](../llms.txt) 找到 [AGENTS.md](../AGENTS.md) 和[操作速查表](https://github.com/genglyu/weftlark-protocol/blob/main/reference/OPERATIONS.md)。知道操作名时直接传给 `--operation`，不必先加载整套案例。
2. 未知操作名或案例编号时运行 `python3 -B protocol/reference.py --catalog`。目录的 `format` 是资料格式版本，`base` 是基础协议版本。可选扩展的封装和案例仍在各自文档里。
3. `--case` 返回 `steps`。每步的 `line` 是保留原始拼写的字符串。送给测试适配器时只加换行，避免重排键或消除重复键。`expected` 是独立预期，不能当成现场回执。
4. 先核对原始 JSON，再校验[输入结构](https://github.com/genglyu/weftlark-protocol/blob/main/reference/event.schema.json)和[答复结构](https://github.com/genglyu/weftlark-protocol/blob/main/reference/reply.schema.json)。之后仍需重放完整前缀，核对角色、代次、时钟与状态。JSON Schema 无法恢复已被解析器丢弃的重复键或区分全部数字字面量。

## 可选的静态 HTTP 接口

[OpenAPI](https://spec.openapis.org/oas/v3.1.2.html)描述 HTTP 操作。织翎的[控制与通信边界](https://github.com/genglyu/weftlark-protocol/blob/main/guides/transport.md)允许进程内调用或不同的消息传输。这里把 OpenAPI 限定在文档查询一侧。导出的 `openapi.json` 和所有响应放在同一个目录，导出工具本身不启动服务。

```sh
python3 -B tools/export_reference.py --output build/reference-demo
python3 -B -m http.server 8765 --bind 127.0.0.1 --directory build/reference-demo
```

输出目录必须尚未存在。再次导出时换一个新目录，避免混用不同提交。只提供这个目录，不要把仓库根目录、设备日志或凭据交给静态服务器。示例服务器仅供本机开发，使用完毕按 Ctrl+C 停止。

在另一终端读取一次。文档客户端可从 `http://127.0.0.1:8765/openapi.json` 导入同一份契约。若客户端不解析相对服务器地址，将服务根地址设为该文档所在的目录。仓库没有常驻的公共控制服务。

```sh
curl -fsS http://127.0.0.1:8765/operations/ack.json
curl -fsS http://127.0.0.1:8765/cases/C4-01.json
```

| operationId | GET | 返回 |
| --- | --- | --- |
| `getCatalog` | `/catalog.json` | 基础版操作清单、案例说明和事件数 |
| `getOperation` | `/operations/{name}.json` | 指定操作的角色、字段类型和成功样例位置 |
| `getCase` | `/cases/{id}.json` | 原始输入行与预期答复，包含有意构造的失败记录 |
| `getSchema` | `/schemas/{kind}.json` | `event` 或 `reply` 的 [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12/json-schema-core) |

找不到案例时，HTTP 层返回 404。成功取得一条拒绝案例时，HTTP 层返回 200，具体拒绝原因在 `steps[].expected.code`。即使路径里出现 `commit`，读取的也只是操作说明。此接口不接收动作，不访问运行中的机器人，不上传现场数据。

## 验证或更新资料

```sh
tools/check.sh docs
python3 -m venv build/docs-venv
build/docs-venv/bin/python -m pip install -r tools/requirements-docs.txt
PYTHON="$PWD/build/docs-venv/bin/python" tools/check.sh docs
```

第一次检查只需要标准库，会明确跳过没有安装的外部校验器。第二次还会按 OpenAPI 和 JSON Schema 校验导出结果。CI 单独安装开发依赖，默认核心、查询、导出均不依赖这些包。

修改基础字段或案例时，在协议仓按[生成说明](https://github.com/genglyu/weftlark-protocol/blob/main/guides/getting-started.md)更新派生文件和独立测试。框架更新子模块后，运行 `python3 -B tools/export_reference.py --write` 刷新 [docs/openapi.json](openapi.json)，检查差异和文档测试。生成过程不更新控制器、不替换协议提交、不发布网页。

## English summary

Start with `python3 -B protocol/reference.py --operation commit` and `--case T-09`. The first answer gives a one-based sample locator. The second shows why a well-formed request from the wrong role must fail. Preserve each original `line` when testing malformed JSON. The optional exporter builds a fresh static directory. Serve that directory on loopback and import its `openapi.json`. The four GET routes return reference material only. A successful HTTP response can contain an expected protocol rejection.

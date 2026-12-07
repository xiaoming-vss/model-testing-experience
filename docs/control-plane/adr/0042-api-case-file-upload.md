# ADR 0042 API 用例支持 multipart 文件上传

- 状态：已接受
- 日期：2026-11-30
- 取代：—
- 被取代：—
- 关联：[ADR 0017](0017-api-design-before-generation.md)、[ADR 0027](0027-project-owned-api-ui-test-suites.md)、[文件存储](../file-storage.md)

## 背景

API 测试原先只有 `none/json/form/raw` 四种请求体类型。接口库导入 OpenAPI/Swagger 时，`multipart/form-data` 被降级为 `form`，同时保留 `Content-Type: multipart/form-data` 请求头；API 用例没有文件字段，Worker 对 `form` 只发送 `application/x-www-form-urlencoded` 内容。结果是文件上传接口无法在用例中表达，也无法被正确执行，生成链路和手工编辑都没有对应能力。

## 决策

- **独立请求体类型**：新增 `bodyType: "multipart"`，不与 `form` 混用。文本部件保存在 `bodyJson`（JSON 对象字符串），文件部件保存在 `api_cases.files_json`。
- **文件部件只存元数据**：`files_json` 保存 `field/fileId/filename/contentType/size/sha256`，文件正文只存在对象存储。创建和更新请求只提交 `{field, fileId}`，服务端从 `stored_files` 派生其余字段，避免客户端伪造元数据。
- **绑定与占位**：文件通过统一文件存储上传，`purpose="api_case_file"`、`resource_type="api_case"`、`resource_id=case_id`。允许 `fileId` 为空的占位部件，供生成链路下一期使用；运行前必须全部绑定，未绑定返回 400 并列出字段。
- **接口库保留 multipart**：OpenAPI 3 `multipart/form-data` 与 Swagger 2 含 `type: file` 的 `formData` 导入为 `multipart`，不再降级为 `form`；binary/file 字段保留在 schema 中，示例生成跳过文件字段。
- **Worker 内部取文件**：新增 `GET /internal/api-worker/tasks/{taskId}/files/{fileId}?workerId=`。控制面校验 Worker Token、任务租约、Worker、项目、用例/运行归属及冻结元数据后流式返回字节；Worker 不接触 S3 凭据或签名 URL。
- **Worker 构造 multipart**：Worker 按文件部件顺序自行编码 boundary body（支持零文件部件），通过 httpx `content=` 发送；发送前删除手工 `Content-Type`，由 Worker 写入带 boundary 的头。请求快照只记录文件元数据，不记录文件正文。
- **限制**：任意扩展名，单文件 50 MiB；单用例最多 10 个部件、总大小 100 MiB。文件仅在控制面授权后下发给 Worker，不直接暴露浏览器下载。
- **兼容与部署**：新增可选响应字段和 bodyType 值。旧 Worker 会把 multipart 当作未知类型发送空 body，因此发布顺序为先把全部 api-ui-worker 升级到支持 multipart 的版本，再升级 control-plane/Studio 并开放入口。
- **生成链路**：本期只做手工全链路。AI 三阶段的 `files` 提取/设计/生成与占位规则下一期实现；本期用例契约已能保存空 `fileId` 占位，不需要再次改表。

## 后果

- API 用例可以表达并执行文件上传接口；缺文件反向用例通过零文件部件的 multipart 请求保持真实媒体类型。
- 文件替换或解绑使旧文件进入到期清理，可执行任务依赖的冻结文件继续保留。用例删除按原顺序移除关联任务及运行，清理器回收不再引用的私有文件。历史运行报告只保留文件元数据。
- 任意扩展名只经控制面流式下发给 Worker，上传仍经过现有 S3 校验、项目权限和清理生命周期。

## 拒绝的替代方案

- **继续复用 `form`**：无法区分 urlencoded 与 multipart，也无法携带文件部件，Worker 发送语义错误。
- **把文件正文写进用例 JSON/快照**：数据库和快照会膨胀，且绕过对象存储、权限和清理。
- **Worker 直接拿 S3 签名 URL 或凭据**：扩大凭据暴露面，与现有 Worker 文件交付模型不一致。
- **使用 httpx `files=` 发空文件列表伪造 multipart**：httpx 在 files 为空时回退 urlencoded，缺文件反向用例无法保持 multipart。
- **本期同时改造 AI 三阶段**：改动面覆盖四个项目且依赖手工链路先稳定；先交付执行闭环，下一期复用占位模型。

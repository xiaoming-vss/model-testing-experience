# ADR 0050 项目测试数据与执行版本

- 状态：已接受
- 日期：2026-12-07
- 取代：—
- 被取代：—
- 关联：[ADR 0042](0042-api-case-file-upload.md)、[文件存储](../file-storage.md)

项目资产库以 `assetId` 标识一份共享文件。每次上传通过统一文件存储核验，发布后生成不可变版本。版本使用 `stored_files.file_id` 作为执行和下载标识，`test_data_versions` 保存所属资产及版本号。发布事务锁定首版以串行分配版本号，只有核验完成的对象才可发布。已发布的对象保留以供已有引用和在途运行使用。

API multipart 和性能用例继续使用 `fileId`，元数据可附带 `testDataVersion`。UI 新增 `upload_file`，在步骤的 `testDataFile` 中冻结同形文件元数据。三类配置写入时都校验版本归属。UI Worker 通过当前任务租约和运行快照获取上传文件，性能 Worker 继续使用原数据下发协议。旧运行与原用例私有文件保留原契约。

发布顺序先升级 API/UI Worker，再用更新后的单一基线初始化数据库并部署控制面和 Studio。已有数据库执行单一基线的空库重建或经维护者审定的结构同步流程。新版 UI 步骤要求所有消费 UI 队列的 Worker 已支持 `upload_file`。

# 用户信息 API

当前学生端通过 Django 同源 API 向 SQLite 的“用户信息”表真实写入数据。管理员账号与学生邮箱账号独立；接口只操作当前已登录学生的记录，不提供任意用户资料写入或全表读取。

## 接口

| 方法与路径 | 行为 | 成功状态 |
| --- | --- | --- |
| POST /api/v1/me/user-information | 首次创建本人资料 | 201，Location 为同一路径 |
| GET /api/v1/me/user-information | 读取本人已创建的资料 | 200；尚未创建时 404 |
| PATCH /api/v1/me/user-information | 修改本人已有资料 | 200 |
| GET /api/v1/me | 登录后恢复本人资料和状态 | 200；含 user_information_exists |

先 GET /api/v1/config 获得 django_csrf 和对应 csrftoken Cookie，再通过学生 ID 注册或登录获得学生会话（主流程：POST /api/v1/auth/register、POST /api/v1/auth/login，学生 ID 为 1–40 位字母、数字、下划线或连字符，NFKC 归一化且大小写不敏感，密码注册 6–128 位；/auth/email-code 与 /auth/verify 仅为兼容保留）；注册/登录返回的 csrf 是第二个业务校验令牌。所有写入要求同源 Origin、X-CSRFToken 和 X-Campus-CSRF，并携带 HttpOnly 的 campus_session Cookie。原生表记录是否存在由服务端返回，前端据此选择 POST 或 PATCH。

## 新增请求示例

示例仅使用虚构测试资料，不代表已核实邮箱或学生身份：

```json
{
  "version": 0,
  "profile": {
    "nickname": "测试同学",
    "age": 21,
    "country": "测试地区",
    "zodiac": "双子座",
    "mbti": "INTJ",
    "major": "计算机科学",
    "year": "大二",
    "bio": "喜欢桌游和观鸟",
    "interests": ["桌游", "观鸟", "黑胶唱片"],
    "country_visible": false,
    "zodiac_visible": false
  },
  "private": {
    "student_id": "EXAMPLE-001",
    "whatsapp": "wx_example_01",
    "instagram": "dy_example_01"
  }
}
```

version 必须使用最新 GET /me 返回值，已有旧资料时不一定是 0。首次新增只要求昵称和整数年龄（2026-12-10 起）；学生 ID、微信号和抖音号为选填，提交空字符串即删除已保存的值（字段名 whatsapp 存放微信号，格式 1–30 位字母、数字或 _.+-；instagram 存放抖音号，可带前导 @，格式 1–30 位字母、数字或 ._-）。mbti 选填，须为空或四字母类型（如 INTJ），大小写不敏感并转为大写。学生 ID 变更不再影响核验状态；修改可仅提交需要变更的 profile/private 字段。兴趣最多 20 项，每项 30 字，按归一化结果去重。年龄 1–120 是字段校验范围，不代表已确认运营年龄政策。

成功返回 user、profile、private、version、visibility、verification、media、user_information_exists 和 request_id；私密内容只返回给本人。客户端不能提交 id、user_id、owner_id、email、campus、student_id_hash、照片 UUID 或创建时间等系统字段；version 仅用于并发校验，成功后的新版本由服务器生成。头像和照片通过原媒体上传接口处理，由服务器检查归属后同步引用。

## 修改请求示例

```json
{"version": 1, "profile": {"nickname": "新的昵称", "interests": ["观鸟", "桌游"]}}
```

修改前应重新读取版本。成功后以返回数据更新页面；发生 409 时保留用户输入，提示重新加载，不自动覆盖。

## 错误与权限

| 状态 | 含义 |
| --- | --- |
| 400 | 格式、必填或字段校验失败，或夹带未允许字段 |
| 401 | 未登录、会话过期、账号停用；管理员登录不能替代学生会话 |
| 403 | 同源或 CSRF 校验失败 |
| 404 | 本人原生记录尚未创建，或资源不可见 |
| 405 | 方法不支持 |
| 409 | 重复新增、版本或学号冲突；写入整体回滚 |
| 413 / 415 | 请求过大或内容类型不是所需 JSON |
| 429 | 登录或发码过于频繁 |
| 503 | 依赖暂不可用，不能当成保存成功 |

错误仅返回说明和 request_id，不输出密钥、数据库异常或其他用户信息。学号与联系方式落库为 Fernet 密文，学号按校园 HMAC 去重。公开资料继续白名单序列化，照片审核、资格核验、暂停与拉黑规则继续生效。

## 数据与事务

当前用户信息表为 23 个字段（含 mbti 与 version）。原生资料与兼容业务状态在同一 Django 数据库和事务提交；旧兼容 /me/profile 也会落入原生表。写入异常不会留下仅一边更新的资料。更换学号不影响核验状态；照片上传后重新编码并自动批准（approved），文件仅在数据库事务提交后（on_commit）写入或删除，回滚时不留文件变更；媒体修改同步本人照片引用，注销同时删除原生资料并撤销会话。

本机已将旧学生 SQLite 库只读导入当前 .runtime/django.sqlite3，保留旧库与迁移前备份，图片和密钥路径不变。导入命令仅用于切换：目标有不同数据时拒绝覆盖；切换后不要再次从旧库覆盖新增记录。会话与治理仍复用 SQL 服务，尚未完成全部 ORM 改造。

本机默认不发送真实邮件，邮箱验证码仅写入测试收件箱；真实 SMTP、学校核验、生产 PostgreSQL、容量与线上部署仍须独立验收。API 的持久化能力不等于当前线上原型已接入后端。

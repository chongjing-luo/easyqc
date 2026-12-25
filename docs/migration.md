# 迁移旧版项目

只有很早的版本建的项目需要迁移：打开时提示“项目设置必须使用 schema_version 3”，或者里面用的是 `ezqc`、`ezqcid` 这样的旧名字。

迁移在原来的位置转换设置、模块、名单和评分，之前会完整备份。先关闭 EasyQC，然后在源码文件夹里运行：

```bash
source .venv/bin/activate
python scripts/migrate_project_schema_v3.py \
  --registry "$PWD/userdata/projects.json" \
  --project <项目名> \
  --backup-parent ~/easyqc_backups
```

`--registry` 是项目列表的位置。上面是源码安装的；用安装包时见用户手册 [11.6 节](manual/zh-CN/11-install.md)。

脚本依次做这些事，任何一步不通过就停下，原项目不变：

1. 找到项目，拒绝符号链接和意外的目录结构；
2. 备份整个项目和项目列表，生成 SHA-256 清单；
3. 确认备份期间项目没有被改动；
4. 在旁边的暂存目录里转换，并用当前版本完整读取、汇总一遍；
5. 全部通过后换上新项目，再读一遍；
6. 写出 `migration_report.json` 和 `ROLLBACK.md`。

迁移后打开项目看一看：名单、结果、一条已有的评分，再保存一条测试修改。

## 退回去

关闭 EasyQC，把现在的项目文件夹改个名字留着，按备份目录里的 `ROLLBACK.md` 复制回来。

## 注意

- 不要手工把 `schema_version` 改成 3，也不要手工改评分文件的名字。
- 旧版用 SQL 写的筛选不能带过来，用筛选窗口重新设一次。

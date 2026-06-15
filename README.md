# Rancher 可视化安装器

一个 Docker 化的 Rancher Prime / Prime GC 单节点 RKE2 可视化安装器。

## 本地运行

```bash
docker build -t rancher-install:latest .
docker run --rm -p 8080:8080 -v rancher-install-data:/root/rancher-install/data rancher-install:latest
```

访问 `http://localhost:8080`。

## SSH 用户要求

默认 SSH 用户是 `ubuntu`。该用户需要能免密执行 sudo，否则远端安装 RKE2、写入 `/etc`、启动 systemd 和 Docker 时会失败。

在目标节点上可用如下方式配置：

```bash
echo 'ubuntu ALL=(ALL) NOPASSWD:ALL' | sudo tee /etc/sudoers.d/90-rancher-install
sudo chmod 440 /etc/sudoers.d/90-rancher-install
sudo visudo -cf /etc/sudoers.d/90-rancher-install
```

## 功能

- Web UI 配置 Rancher 类型、Rancher 版本、RKE2 版本、离线仓库、证书、RKE2 节点、Nginx 节点和 Helm 参数。
- 支持在线获取 Rancher releases 并缓存；Prime GC 自动追加 `-ent`。
- 支持命令预览和一键 SSH 执行。
- 支持自签名证书生成和权威证书上传。
- 通过 SSE 查看实时安装日志。

`data.ekbf` 来自 arnav-kr/emoji-kitchen 的 Go 包，按其 EKBF v1 格式读取。

组合图片仍从数据文件记录的 Google 静态资源地址按需下载，并在进程内缓存；首次发送需要机器人服务器能访问 `www.gstatic.com`。

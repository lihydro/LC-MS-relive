# LC-MS 项目 API 接口协议文档

此文档很可能已经过时，请查看最新代码

## 概述
本文档描述了 LC-MS 液相色谱-质谱联用智能谱图分析系统的 API 接口协议。

## 基础信息
- 协议：HTTP/HTTPS
- 地址：http://0.0.0.0:5000
- 前缀：所有 API 接口均以 `/api` 为前缀
- 跨域：允许所有来源的跨域请求

## 文件上传接口

### 1. 文件上传
- **接口地址**: `POST /api/upload/`
- **功能描述**: 上传文件到服务器
- **请求参数**:
  - `file`: 文件对象 (multipart/form-data)
  - `remark`: 备注信息 (form-data, 可选)
- **支持格式**: `.txt`, `.xlsx`, `.csv`, `.mzml`, `.raw`, `.zip`
- **文件大小限制**: 1GB
- **请求示例**:
  ```javascript
  const formData = new FormData();
  formData.append('file', fileInput.files[0]);
  formData.append('remark', '测试上传');
  
  fetch('/api/upload/', {
    method: 'POST',
    body: formData
  })
  ```
- **响应示例**:
  ```json
  {
    "filename": "test.mzml",
    "path": "E:\\software\\Project\\LC-MS\\file\\uploaded\\abc123def456.mzml",
    "remark": "测试上传"
  }
  ```
- **错误响应**:
  - `400 Bad Request`: 不支持的文件类型或文件大小超过限制
  - `422 Unprocessable Entity`: 缺少必需的文件参数

### 2. 文件下载
- **接口地址**: `GET /api/download/{filename}`
- **功能描述**: 下载指定文件
- **路径参数**:
  - `filename`: 文件名
- **请求示例**:
  ```javascript
  fetch('/api/download/test.mzml')
  ```
- **响应**: 文件二进制流
- **错误响应**:
  - `404 Not Found`: 文件不存在

## 前端接口

### 3. 健康检查
- **接口地址**: `GET /api/health`
- **功能描述**: 检查服务健康状态
- **请求示例**:
  ```javascript
  fetch('/api/health')
  ```
- **响应示例**:
  ```json
  {
    "status": "ok",
    "service": "lc-ms-api"
  }
  ```

### 4. 开始分析（预留）
- **接口地址**: `POST /api/analysis/upload`
- **功能描述**: 上传 mzML 文件并开始分析（预留接口）
- **请求体**:
  ```json
  {
    "file_name": "string",
    "options": {}
  }
  ```
- **响应示例**:
  ```json
  {
    "code": 0,
    "message": "接口预留：分析任务已接收",
    "data": {
      "file_name": "string",
      "task_id": "demo-001"
    }
  }
  ```

### 5. 获取数据库列表（预留）
- **接口地址**: `GET /api/database/list`
- **功能描述**: 获取数据库列表（预留接口）
- **请求示例**:
  ```javascript
  fetch('/api/database/list')
  ```
- **响应示例**:
  ```json
  {
    "code": 0,
    "message": "接口预留：返回数据库列表",
    "data": []
  }
  ```

### 6. 帮助信息（预留）
- **接口地址**: `GET /api/help`
- **功能描述**: 获取帮助信息（预留接口）
- **请求示例**:
  ```javascript
  fetch('/api/help')
  ```
- **响应示例**:
  ```json
  {
    "code": 0,
    "message": "接口预留：帮助页面内容",
    "data": {
      "title": "使用说明",
      "content": ""
    }
  }
  ```

## 静态资源接口

### 7. 首页
- **接口地址**: `GET /`
- **功能描述**: 返回首页 HTML 页面
- **响应**: [index.html](file:///e:/software/Project/LC-MS/HTML/template/index.html) 文件内容

### 8. 上传页面
- **接口地址**: `GET /upload`
- **功能描述**: 返回文件上传页面
- **响应**: [upload.html](file:///e:/software/Project/LC-MS/HTML/template/upload.html) 文件内容

### 9. 静态资源
- **接口地址**: `GET /static/{path}`
- **功能描述**: 提供静态文件服务
- **路径**: 映射到 `HTML/template` 目录下的静态文件

## 错误码说明
- `200`: 成功
- `400`: 请求参数错误（如不支持的文件类型、文件过大）
- `404`: 资源不存在
- `422`: 参数验证失败
- `500`: 服务器内部错误

## 注意事项
1. 所有文件上传接口均需使用 `multipart/form-data` 格式
2. 文件名会被系统重新生成唯一标识符，保留原扩展名
3. 上传目录为项目根目录下的 `file/uploaded` 文件夹
4. 支持跨域请求，允许所有来源
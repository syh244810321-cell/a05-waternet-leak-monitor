# WaterNet C++ 实时计算引擎

> 第四阶段第1步 · C++23 跨语言算力模块

## 功能概述

| 模块 | 功能 |
|------|------|
| `noise_denoiser` | 声波噪声降噪（中值滤波 + Butterworth IIR + 特征提取） |
| `hydraulic_solver` | 管网水力平差（Hardy-Cross 迭代法，Darcy-Weisbach） |
| `epanet_runner` | EPANET 2.2 水力仿真（可选，支持 Hardy-Cross Fallback） |
| `zmq_publisher` | ZeroMQ PUB 数据推送（FLOW_AGG → Java 后端） |
| `pg_reader` | PostgreSQL 数据读取（噪声 / 设备 / 拓扑） |

## 依赖

| 库 | 版本 | 安装方式 |
|----|------|----------|
| libzmq | >= 4.3 | `vcpkg install zeromq:x64-mingw-dynamic` |
| libpqxx | >= 7.x | `vcpkg install libpqxx:x64-mingw-dynamic` |
| CMake | >= 3.25 | `scoop install cmake` |
| GCC (MinGW) | >= 16（C++23） | `scoop install mingw` |
| Ninja | 任意 | `scoop install ninja` |
| EPANET Toolkit | 2.2（可选） | 将 `epanet2.dll` 放入 `epanet/lib/` |

## 目录结构

```
cpp-engine/
├── CMakeLists.txt          # 构建配置（含 EPANET 可选开关）
├── README.md
├── .gitignore
├── config/
│   └── engine.env          # 运行时配置（PG连接/ZMQ地址/计算周期）
├── epanet/
│   ├── epanet2_2.h         # EPANET 2.2 新版 API 头文件
│   ├── epanet2_enums.h
│   └── lib/                # 放置 epanet2.dll（启用精确仿真时）
├── include/
│   ├── wn_print.h          # MinGW 兼容补丁（替代 <print>）
│   ├── noise_denoiser.h
│   ├── hydraulic_solver.h
│   ├── epanet_runner.h
│   ├── zmq_publisher.h
│   └── pg_reader.h
└── src/
    ├── noise_denoiser.cpp
    ├── hydraulic_solver.cpp
    ├── epanet_runner.cpp
    ├── zmq_publisher.cpp
    ├── pg_reader.cpp
    └── main.cpp
```

## 构建

### 前置条件

```powershell
# 安装工具链（已有可跳过）
scoop install mingw cmake ninja

# 安装依赖库（vcpkg）
cd C:\vcpkg
.\vcpkg install zeromq:x64-mingw-dynamic libpqxx:x64-mingw-dynamic
```

### 编译（Fallback 模式，无需 EPANET）

```powershell
cd cpp-engine

cmake -B build -G "Ninja" `
  -DCMAKE_BUILD_TYPE=Release `
  -DCMAKE_C_COMPILER=gcc `
  -DCMAKE_CXX_COMPILER=g++ `
  -DCMAKE_TOOLCHAIN_FILE=C:/vcpkg/scripts/buildsystems/vcpkg.cmake `
  -DVCPKG_TARGET_TRIPLET=x64-mingw-dynamic

cmake --build build -j8
```

### 编译（启用 EPANET 精确仿真）

先将 `epanet2.dll` 放入 `epanet/lib/`，然后：

```powershell
cmake -B build -G "Ninja" `
  -DCMAKE_BUILD_TYPE=Release `
  -DCMAKE_C_COMPILER=gcc `
  -DCMAKE_CXX_COMPILER=g++ `
  -DCMAKE_TOOLCHAIN_FILE=C:/vcpkg/scripts/buildsystems/vcpkg.cmake `
  -DVCPKG_TARGET_TRIPLET=x64-mingw-dynamic `
  -DSWN_USE_EPANET=ON

cmake --build build -j8
```

## 运行

```powershell
.\build\waternet_engine.exe
```

配置文件位于 `build/config/engine.env`（构建时自动拷贝），修改后重启生效。

## 与 Java 后端的协议

| 角色 | Socket | 操作 | 地址 |
|------|--------|------|------|
| **C++ 引擎** | ZMQ_PUB | bind | `tcp://127.0.0.1:15555` |
| **Java 后端** | ZMQ_SUB | connect | `tcp://127.0.0.1:15555` |

推送 Topic：`FLOW_AGG`，Body：UTF-8 JSON，字段与 `FlowAggMessage.java` 完全对齐。

## 已知兼容性说明

- **MinGW `std::println` 链接问题**：GCC 16 on Windows 的 `<print>` 依赖的运行时函数尚未在 MinGW 中实现，项目使用 `include/wn_print.h` 作为兼容替代（通过 `fputs(stdout)` 实现等效输出）。

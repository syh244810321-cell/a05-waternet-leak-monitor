cmake_minimum_required(VERSION 3.25)
project(waternet_cpp_engine
    VERSION     1.0.0
    DESCRIPTION "WaterNet C++ 实时计算引擎（声波降噪 / 水力平差 / EPANET / ZeroMQ）"
    LANGUAGES   CXX)

# ============================================================
# C++23 标准（std::print / std::println / std::format 均属 C++23）
# ============================================================
set(CMAKE_CXX_STANDARD          23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS        OFF)

# ============================================================
# 构建类型默认 Release
# ============================================================
if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

# ============================================================
# 编译器警告 & MinGW 专项修复
# ============================================================
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    add_compile_options(
        -Wall -Wextra -Wpedantic
        -Wno-unused-parameter
        -Wno-deprecated-declarations
    )
    # MinGW：强制 UTF-8 源码 & 执行字符集，解决中文注释乱码
    if(WIN32)
        add_compile_options(-finput-charset=UTF-8 -fexec-charset=UTF-8)
    endif()
elseif(MSVC)
    add_compile_options(/W4 /utf-8 /wd4100)
endif()

# ============================================================
# 选项开关
# ============================================================
option(SWN_USE_EPANET
    "启用 EPANET Toolkit 精确仿真（默认关闭，使用 Hardy-Cross Fallback）" OFF)

# ============================================================
# 依赖查找策略
#
#   优先级：vcpkg CONFIG  →  PkgConfig  →  手动路径
#
#   vcpkg MinGW 安装命令（项目根目录执行一次）：
#     vcpkg install zeromq:x64-mingw-dynamic libpqxx:x64-mingw-dynamic
#
#   cmake 时加：
#     -DCMAKE_TOOLCHAIN_FILE=C:/vcpkg/scripts/buildsystems/vcpkg.cmake
#     -DVCPKG_TARGET_TRIPLET=x64-mingw-dynamic
#
#   若使用 pkg-config（scoop install pkg-config），无需额外参数。
# ============================================================

# ── 1. ZeroMQ ────────────────────────────────────────────────
find_package(ZeroMQ CONFIG QUIET)
if(ZeroMQ_FOUND)
    if(TARGET libzmq)
        set(ZMQ_LINK_TARGET libzmq)
    elseif(TARGET libzmq-static)
        set(ZMQ_LINK_TARGET libzmq-static)
    endif()
    message(STATUS "[ZMQ] 找到（vcpkg CONFIG）: ${ZMQ_LINK_TARGET}")
else()
    find_package(PkgConfig QUIET)
    if(PkgConfig_FOUND)
        pkg_check_modules(ZMQ REQUIRED libzmq)
        set(ZMQ_LINK_TARGET ${ZMQ_LIBRARIES})
        message(STATUS "[ZMQ] 找到（PkgConfig）: ${ZMQ_LIBRARIES}")
    else()
        message(FATAL_ERROR
            "[ZMQ] 未找到 ZeroMQ！\n"
            "方案A（vcpkg）: vcpkg install zeromq:x64-mingw-dynamic\n"
            "               cmake 时加 -DCMAKE_TOOLCHAIN_FILE=C:/vcpkg/scripts/buildsystems/vcpkg.cmake\n"
            "方案B（scoop）: scoop install pkg-config\n"
            "               然后手动指定 ZMQ 路径（见下方 ZeroMQ_DIR 选项）")
    endif()
endif()

# ── 2. libpqxx（PostgreSQL C++ 客户端）───────────────────────
find_package(libpqxx CONFIG QUIET)
if(libpqxx_FOUND)
    message(STATUS "[PQXX] 找到（vcpkg CONFIG）")
else()
    find_package(PkgConfig QUIET)
    if(PkgConfig_FOUND)
        pkg_check_modules(PQXX REQUIRED libpqxx)
        message(STATUS "[PQXX] 找到（PkgConfig）: ${PQXX_LIBRARIES}")
    else()
        message(FATAL_ERROR
            "[PQXX] 未找到 libpqxx！\n"
            "方案A（vcpkg）: vcpkg install libpqxx:x64-mingw-dynamic\n"
            "方案B（scoop）: scoop install pkg-config，再安装 libpqxx")
    endif()
endif()

# ── 3. EPANET Toolkit（可选）────────────────────────────────
if(SWN_USE_EPANET)
    find_library(EPANET2_LIB
        NAMES epanet2 epanet2_x64 libepanet2
        PATHS ${CMAKE_SOURCE_DIR}/epanet/lib
        NO_DEFAULT_PATH
        DOC "EPANET 2.2 共享库（放入 epanet/lib/）")
    if(NOT EPANET2_LIB)
        message(WARNING
            "[EPANET] 库文件未找到，自动禁用 EPANET 支持。\n"
            "请将 epanet2.dll 放入 cpp-engine/epanet/lib/")
        set(SWN_USE_EPANET OFF)
    else()
        message(STATUS "[EPANET] 找到: ${EPANET2_LIB}")
    endif()
endif()

# ============================================================
# 源文件
# ============================================================
set(ENGINE_SOURCES
    src/noise_denoiser.cpp
    src/hydraulic_solver.cpp
    src/epanet_runner.cpp
    src/zmq_publisher.cpp
    src/pg_reader.cpp
    src/main.cpp)

# ============================================================
# 可执行目标
# ============================================================
add_executable(waternet_engine ${ENGINE_SOURCES})

target_include_directories(waternet_engine PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    # PkgConfig 模式下的额外头文件目录
    $<$<BOOL:${ZMQ_INCLUDE_DIRS}>:${ZMQ_INCLUDE_DIRS}>
    $<$<BOOL:${PQXX_INCLUDE_DIRS}>:${PQXX_INCLUDE_DIRS}>)

# ── libpqxx 链接 ─────────────────────────────────────────────
if(libpqxx_FOUND)
    target_link_libraries(waternet_engine PRIVATE libpqxx::pqxx)
else()
    target_link_libraries(waternet_engine PRIVATE ${PQXX_LIBRARIES})
endif()

# ── ZeroMQ 链接 ──────────────────────────────────────────────
if(ZeroMQ_FOUND)
    target_link_libraries(waternet_engine PRIVATE ${ZMQ_LINK_TARGET})
else()
    target_link_libraries(waternet_engine PRIVATE ${ZMQ_LIBRARIES})
endif()

# ── Windows（MinGW）额外的系统库 ─────────────────────────────
# ZeroMQ 在 Windows 上依赖 Winsock2，MinGW 不会自动链接
if(WIN32 AND CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_link_libraries(waternet_engine PRIVATE
        ws2_32      # Winsock2（ZMQ 依赖）
        mswsock     # Microsoft Windows Socket Extension
        iphlpapi    # IP Helper API（ZMQ 依赖）
    )
endif()

# ── EPANET 条件链接 ───────────────────────────────────────────
if(SWN_USE_EPANET)
    target_compile_definitions(waternet_engine PRIVATE SWN_USE_EPANET)
    target_include_directories(waternet_engine PRIVATE ${CMAKE_SOURCE_DIR}/epanet)
    target_link_libraries(waternet_engine PRIVATE ${EPANET2_LIB})
    message(STATUS "[EPANET] 精确仿真模式已启用")
else()
    message(STATUS "[EPANET] 使用 Hardy-Cross Fallback（无需 EPANET 库）")
endif()

# ============================================================
# 构建后：拷贝运行时配置到输出目录
# ============================================================
add_custom_command(TARGET waternet_engine POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E make_directory
        $<TARGET_FILE_DIR:waternet_engine>/config
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        ${CMAKE_SOURCE_DIR}/config/engine.env
        $<TARGET_FILE_DIR:waternet_engine>/config/engine.env
    COMMAND ${CMAKE_COMMAND} -E make_directory
        $<TARGET_FILE_DIR:waternet_engine>/epanet
    COMMENT "拷贝 engine.env 到构建目录")

# EPANET DLL 自动拷贝到 exe 同目录（运行时依赖）
if(SWN_USE_EPANET)
    add_custom_command(TARGET waternet_engine POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            ${CMAKE_SOURCE_DIR}/epanet/lib/epanet2.dll
            $<TARGET_FILE_DIR:waternet_engine>/epanet2.dll
        COMMENT "拷贝 epanet2.dll 到运行目录"
        VERBATIM)
endif()

# ============================================================
# MinGW 运行时 DLL 拷贝（解决 nanosleep64 / pthread_cond_timedwait64 符号缺失）
#
# vcpkg 的 applocal.ps1 可能拷贝旧版 libwinpthread-1.dll（来自内置 MSYS2），
# 与 scoop MinGW 16.1.0 编译的库 ABI 不兼容。
# 这里强制从 scoop MinGW 当前版本覆盖，保证运行时版本一致。
# ============================================================
if(WIN32 AND CMAKE_CXX_COMPILER_ID MATCHES "GNU")
    # 从编译器路径推导 MinGW bin 目录
    get_filename_component(MINGW_BIN_DIR ${CMAKE_CXX_COMPILER} DIRECTORY)

    foreach(_dll
        libwinpthread-1.dll
        libgcc_s_seh-1.dll
        libstdc++-6.dll)
        if(EXISTS "${MINGW_BIN_DIR}/${_dll}")
            add_custom_command(TARGET waternet_engine POST_BUILD
                COMMAND ${CMAKE_COMMAND} -E copy_if_different
                    "${MINGW_BIN_DIR}/${_dll}"
                    "$<TARGET_FILE_DIR:waternet_engine>/${_dll}"
                COMMENT "拷贝 MinGW 运行时: ${_dll}"
                VERBATIM)
        endif()
    endforeach()
endif()

# ============================================================
# 安装规则
# ============================================================
install(TARGETS waternet_engine RUNTIME DESTINATION bin)
install(DIRECTORY config/ DESTINATION bin/config)
install(DIRECTORY epanet/  DESTINATION bin/epanet PATTERN "*.lib" EXCLUDE)

# ============================================================
# 构建摘要
# ============================================================
message(STATUS "----------------------------------------------")
message(STATUS " 目标:       waternet_engine")
message(STATUS " C++ 标准:   C++23")
message(STATUS " 编译器:     ${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION}")
message(STATUS " 构建类型:   ${CMAKE_BUILD_TYPE}")
message(STATUS " EPANET:     ${SWN_USE_EPANET}")
message(STATUS "----------------------------------------------")

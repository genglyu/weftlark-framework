cmake_minimum_required(VERSION 3.21)
project(Weftlark VERSION 0.2.0 LANGUAGES CXX)

# Prefer the newest mode known to both CMake and this toolchain. Keep the
# public header requirement separate so SDK users can still build in C++20.
if(NOT DEFINED CMAKE_CXX_STANDARD)
  foreach(standard IN ITEMS 26 23 20)
    if("cxx_std_${standard}" IN_LIST CMAKE_CXX_COMPILE_FEATURES)
      set(CMAKE_CXX_STANDARD ${standard})
      break()
    endif()
  endforeach()
endif()
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

include(GNUInstallDirs)
include(CMakePackageConfigHelpers)
if(PROJECT_IS_TOP_LEVEL)
  option(BUILD_TESTING "Build the comparison tests and require the protocol checkout" OFF)
  include(CTest)
endif()

option(WEFTLARK_BUILD_EXAMPLES "Build the offline C++ skill example" OFF)
option(WEFTLARK_BUILD_REPLAY "Build the JSON Lines adapter (requires nlohmann_json 3.11+)" OFF)
option(WEFTLARK_BUILD_BENCHMARK "Measure the native loop on this host" OFF)
option(WEFTLARK_TEST_REPL "Run the optional clang-repl development probes" OFF)
option(WEFTLARK_TEST_FTLC "Check the optional FTLC edit and diagnostic loop" OFF)
set(WEFTLARK_SIM_PYTHON "" CACHE FILEPATH "Optional Python with MuJoCo for offline rail tests")

add_library(weftlark cpp/src/runtime.cpp cpp/src/types.cpp)
add_library(weftlark::runtime ALIAS weftlark)
set_target_properties(weftlark PROPERTIES EXPORT_NAME runtime)
target_compile_features(weftlark PUBLIC cxx_std_20)
target_include_directories(weftlark PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/cpp/include>
  $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>)

if(WEFTLARK_BUILD_EXAMPLES)
  add_executable(weftlark-demo examples/cpp/skills.cpp)
  target_link_libraries(weftlark-demo PRIVATE weftlark::runtime)
  install(TARGETS weftlark-demo RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}
    COMPONENT examples EXCLUDE_FROM_ALL)
endif()
if(WEFTLARK_BUILD_BENCHMARK)
  add_executable(weftlark-bench cpp/tools/benchmark.cpp)
  target_link_libraries(weftlark-bench PRIVATE weftlark::runtime)
endif()
if(WEFTLARK_BUILD_REPLAY)
  find_package(nlohmann_json 3.11 CONFIG REQUIRED)
  add_executable(weftlark-replay cpp/tools/replay.cpp)
  target_link_libraries(weftlark-replay PRIVATE weftlark::runtime nlohmann_json::nlohmann_json)
endif()

if(PROJECT_IS_TOP_LEVEL AND BUILD_TESTING)
  if(WEFTLARK_SIM_PYTHON AND NOT WEFTLARK_BUILD_REPLAY)
    message(FATAL_ERROR "The rail tests need WEFTLARK_BUILD_REPLAY=ON")
  endif()
  set(spec "${CMAKE_CURRENT_SOURCE_DIR}/protocol")
  if(NOT EXISTS "${spec}/VERSION")
    message(FATAL_ERROR "Initialize the protocol with git submodule update --init --recursive")
  endif()
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${spec}/VERSION")
  file(STRINGS "${spec}/VERSION" protocol_version LIMIT_COUNT 1)
  add_executable(weftlark-tests cpp/tests/runtime.cpp)
  target_link_libraries(weftlark-tests PRIVATE weftlark::runtime)
  target_compile_definitions(weftlark-tests PRIVATE WEFTLARK_EXPECT_VERSION="${protocol_version}")
  add_test(NAME native COMMAND weftlark-tests)
  if(TARGET weftlark-demo)
    add_test(NAME skills COMMAND weftlark-demo)
  endif()
  find_package(Python3 3.10 COMPONENTS Interpreter REQUIRED)
  set(py "${Python3_EXECUTABLE}" -B)
  add_test(NAME protocol.lint COMMAND ${py} "${spec}/conformance.py" --lint)
  add_test(NAME protocol.runner COMMAND ${py} -m unittest discover -s "${spec}")
  add_test(NAME python.framework COMMAND ${py} -m unittest discover -s tests
           WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}")
  add_test(NAME python.records COMMAND ${py} -m unittest tests.native.program_record
           WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}")
  add_test(NAME protocol.python COMMAND ${py} "${spec}/conformance.py" --
           ${py} "${CMAKE_CURRENT_SOURCE_DIR}/examples/python_peer.py")
  add_test(NAME scope.python COMMAND ${py} "${spec}/conformance.py" --scope --
           ${py} "${CMAKE_CURRENT_SOURCE_DIR}/examples/python_peer.py" --scope trial.1)
  if(WEFTLARK_TEST_REPL)
    add_test(NAME repl COMMAND ${py} "${CMAKE_CURRENT_SOURCE_DIR}/tests/native/repl.py")
    set_tests_properties(repl PROPERTIES ENVIRONMENT
      "WEFTLARK_CXX_STANDARD=$<TARGET_PROPERTY:weftlark,CXX_STANDARD>")
  endif()
  if(WEFTLARK_TEST_FTLC)
    find_program(FTLC_EXECUTABLE NAMES ftlc ftlc-x64-linux
                 PATHS "${CMAKE_CURRENT_SOURCE_DIR}/build/toolchain/bin" REQUIRED)
    add_test(NAME ftlc.edit COMMAND ${py} "${CMAKE_CURRENT_SOURCE_DIR}/tools/measure_edit.py"
             --ftlc "${FTLC_EXECUTABLE}")
  endif()
  if(TARGET weftlark-replay)
    if(WEFTLARK_SIM_PYTHON)
      add_test(NAME simulation.rail COMMAND "${WEFTLARK_SIM_PYTHON}" -B -m tests.native.simulation
               $<TARGET_FILE:weftlark-replay> WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}")
    endif()
    add_test(NAME protocol.cpp COMMAND ${py} "${spec}/conformance.py" -- $<TARGET_FILE:weftlark-replay>)
    add_test(NAME scope.cpp COMMAND ${py} "${spec}/conformance.py" --scope --
             $<TARGET_FILE:weftlark-replay> --scope trial.1)
    add_test(NAME legacy.bridge COMMAND ${py} -m examples.bridge $<TARGET_FILE:weftlark-replay>
             WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}")
    add_test(NAME protocol.differential COMMAND ${py} -m tests.native.differential
             $<TARGET_FILE:weftlark-replay> WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}")
    add_test(NAME protocol.dimensions COMMAND ${py} -m tests.native.dimensions
             $<TARGET_FILE:weftlark-replay> WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}")
  endif()
endif()

set(package_dir "${CMAKE_INSTALL_LIBDIR}/cmake/weftlark")
install(TARGETS weftlark EXPORT weftlarkTargets
  ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR}
  LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
  RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
install(DIRECTORY cpp/include/weftlark DESTINATION ${CMAKE_INSTALL_INCLUDEDIR})
install(FILES LICENSE DESTINATION "${CMAKE_INSTALL_DATADIR}/licenses/weftlark")
install(EXPORT weftlarkTargets FILE weftlarkConfig.cmake
        NAMESPACE weftlark:: DESTINATION "${package_dir}")
write_basic_package_version_file(
  "${CMAKE_CURRENT_BINARY_DIR}/weftlarkConfigVersion.cmake"
  VERSION ${PROJECT_VERSION} COMPATIBILITY SameMinorVersion)
install(FILES "${CMAKE_CURRENT_BINARY_DIR}/weftlarkConfigVersion.cmake" DESTINATION "${package_dir}")
if(TARGET weftlark-replay)
  install(TARGETS weftlark-replay RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
endif()

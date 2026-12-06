cmake_minimum_required(VERSION 3.16)
project(argus_orbslam3_probe CXX)

# ORB-SLAM3 is built outside Git by experiments/slam/orbslam3/scripts/build_orbslam3.sh.
set(ORB_SLAM3_ROOT "$ENV{HOME}/argus-deps/orbslam3/ORB_SLAM3" CACHE PATH "Patched ORB-SLAM3 source/build tree")
if(NOT EXISTS "${ORB_SLAM3_ROOT}/lib/libORB_SLAM3.so")
  message(FATAL_ERROR "libORB_SLAM3.so not found under ${ORB_SLAM3_ROOT}/lib; build ORB-SLAM3 first")
endif()

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
# Same flags as the ORB-SLAM3 build: no -march=native (Eigen alignment must match), headless.
add_compile_options(-O3 -Wall -Wno-deprecated-declarations -Wno-unused-variable -Wno-sign-compare -Wno-reorder)
add_compile_definitions(ORBSLAM3_HEADLESS COMPILEDWITHC11)

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(std_msgs REQUIRED)
find_package(cv_bridge REQUIRED)
find_package(OpenCV 4 REQUIRED COMPONENTS core imgproc)
find_package(Eigen3 3.3 REQUIRED)
find_package(Boost REQUIRED COMPONENTS serialization)

add_executable(history_probe src/history_probe.cpp)
target_include_directories(history_probe PRIVATE
  ${ORB_SLAM3_ROOT}
  ${ORB_SLAM3_ROOT}/include
  ${ORB_SLAM3_ROOT}/include/CameraModels
  ${ORB_SLAM3_ROOT}/Thirdparty/Sophus
  ${EIGEN3_INCLUDE_DIR}
  ${OpenCV_INCLUDE_DIRS})
target_link_libraries(history_probe
  rclcpp::rclcpp
  ${sensor_msgs_TARGETS}
  ${std_msgs_TARGETS}
  cv_bridge::cv_bridge
  ${OpenCV_LIBS}
  ${ORB_SLAM3_ROOT}/lib/libORB_SLAM3.so
  ${ORB_SLAM3_ROOT}/Thirdparty/DBoW2/lib/libDBoW2.so
  ${ORB_SLAM3_ROOT}/Thirdparty/g2o/lib/libg2o.so
  Boost::serialization
  crypto)
set_target_properties(history_probe PROPERTIES
  BUILD_RPATH "${ORB_SLAM3_ROOT}/lib;${ORB_SLAM3_ROOT}/Thirdparty/DBoW2/lib;${ORB_SLAM3_ROOT}/Thirdparty/g2o/lib"
  INSTALL_RPATH "${ORB_SLAM3_ROOT}/lib;${ORB_SLAM3_ROOT}/Thirdparty/DBoW2/lib;${ORB_SLAM3_ROOT}/Thirdparty/g2o/lib")

# Do not export the probe's own template instances: with -rdynamic they would interpose the
# instances inside libORB_SLAM3 (built as C++11).
target_link_options(history_probe PRIVATE -Wl,--no-export-dynamic)

install(TARGETS history_probe DESTINATION lib/${PROJECT_NAME})
ament_package()

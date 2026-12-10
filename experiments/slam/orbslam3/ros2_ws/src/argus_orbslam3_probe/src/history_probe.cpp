// ORB-SLAM3 stereo-inertial history probe (M3-ORB01, #90).
//
// A ROS 2 Jazzy node that feeds the replayed stereo/IMU topics to ORB-SLAM3 and, while the
// estimator runs, exports what ARGUS needs to test the common pose-history contract
// (docs/slam-interface.md):
//
//   poses.jsonl      one line per stereo capture: the pose as published at that moment, with
//                    its capture sequence, native frame/reference-keyframe IDs, map session,
//                    coordinate basis, tracking state and availability times.
//   batches.jsonl    complete corrected-history snapshots of the current map session, read
//                    under ORB-SLAM3's map-update lock: every capture pose reconstructed from
//                    its corrected reference keyframe by ORB-SLAM3's own rule, the native
//                    anchors, culled-anchor ancestry and unresolved captures.
//   events.jsonl     the native event ledger (argus_history patch), derived session events
//                    (start, reset, new map, rebase, merge) and tracking-status changes.
//   snapshots.jsonl  every snapshot attempt, with lock wait, read time and the KeyFrame
//                    pose-write counter before/after (coherence check).
//   resources.jsonl  CPU, RSS and queue counters once per second.
//
// M2-SLM01 (#91): the same pose, batch, event and resources lines are also published, in the
// order they are written, on one std_msgs/String topic (`native_topic`, default
// /orbslam3/argus_native), each with a leading publication counter "n". A pose line is written
// under the same lock as the history reads, so it is always published before any batch that
// contains its capture, and a rebase event before any pose in the new basis. The normalizing
// adapter argus_slam.orbslam3 turns this stream into the common SLAM records. The JSONL files
// stay the native audit copy. The probe itself still emits raw, estimator-specific records.
//
// #151, the input-gap guard. ORB-SLAM3's stereo-inertial tracking needs at least two IMU
// samples from the previous frame's time on: with fewer, Tracking::PreintegrateIMU returns
// early and leaves the frame's preintegration and last-keyframe links null, and tracking then
// dereferences them (Tracking::PredictStateIMU, or KeyFrame::GetImuPosition on a null keyframe
// from Optimizer::PoseInertialOptimizationLastKeyFrame: the pthread_mutex_lock segfault at
// 0x1110). Across a multi-second hole it integrates one interpolated sample over the whole hole.
// So, before a frame is given to ORB-SLAM3:
//   - a frame whose IMU has not arrived after a long hole, or that would bring fewer than two
//     IMU samples since the previous frame, is withheld (a dropped capture with a "withheld"
//     reason); its IMU stays queued for the next frame;
//   - an IMU hole of at most max_imu_gap_s (0.5 s) is passed through: same map;
//   - a longer hole starts a new session before the frame, with ORB-SLAM3's own rule for a
//     timestamp jump: a new map (Tracking::CreateMapInAtlas) once the map has its second
//     inertial BA, else System::ResetActiveMap(). Only the IMU after the hole is passed.
//     System::Reset() is never used (it crashes in stereo-inertial mode, M3-ORB01).
// While no stereo pair has arrived for gap_report_s of wall time, when a frame is withheld for
// an open IMU hole, and before a new session, the node reports the tracking state LOST (a status
// line with a reason), once per gap.

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <csignal>
#include <cstdio>
#include <deque>
#include <fstream>
#include <iomanip>
#include <map>
#include <memory>
#include <mutex>
#include <random>
#include <set>
#include <sstream>
#include <string>
#include <thread>
#include <unistd.h>
#include <vector>

#include <cv_bridge/cv_bridge.hpp>
#include <opencv2/core.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/image.hpp>
#include <sensor_msgs/msg/imu.hpp>
#include <std_msgs/msg/string.hpp>

#include "ArgusHistory.h"
#include "Atlas.h"
#include "ImuTypes.h"
#include "KeyFrame.h"
#include "Map.h"
#include "System.h"
#include "Tracking.h"

namespace
{

using Clock = std::chrono::steady_clock;
namespace ah = ORB_SLAM3::argus_history;

int64_t WallNs()
{
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
           std::chrono::system_clock::now().time_since_epoch()).count();
}

int64_t SteadyNs()
{
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
           Clock::now().time_since_epoch()).count();
}

double MsSince(Clock::time_point t0)
{
  return std::chrono::duration<double, std::milli>(Clock::now() - t0).count();
}

int64_t StampNs(const builtin_interfaces::msg::Time & t)
{
  return static_cast<int64_t>(t.sec) * 1000000000LL + t.nanosec;
}

std::string Uuid4()
{
  static std::mt19937_64 rng(std::random_device{}());
  uint64_t a = rng(), b = rng();
  a = (a & 0xFFFFFFFFFFFF0FFFULL) | 0x0000000000004000ULL;  // version 4
  b = (b & 0x3FFFFFFFFFFFFFFFULL) | 0x8000000000000000ULL;  // variant 10
  char buf[37];
  std::snprintf(
    buf, sizeof(buf), "%08x-%04x-%04x-%04x-%012llx", static_cast<unsigned>(a >> 32),
    static_cast<unsigned>((a >> 16) & 0xFFFF), static_cast<unsigned>(a & 0xFFFF),
    static_cast<unsigned>(b >> 48), static_cast<unsigned long long>(b & 0xFFFFFFFFFFFFULL));
  return buf;
}

const char * StateName(int s)
{
  switch (s) {
    case -1: return "SYSTEM_NOT_READY";
    case 0: return "NO_IMAGES_YET";
    case 1: return "NOT_INITIALIZED";
    case 2: return "OK";
    case 3: return "RECENTLY_LOST";
    case 4: return "LOST";
    case 5: return "OK_KLT";
  }
  return "UNKNOWN";
}

// Pose of the camera in the map: [tx, ty, tz, qx, qy, qz, qw] from ORB-SLAM3's Tcw.
std::string PoseJson(const Sophus::SE3f & Tcw)
{
  const Sophus::SE3f Twc = Tcw.inverse();
  const Eigen::Quaternionf q = Twc.unit_quaternion();
  const Eigen::Vector3f t = Twc.translation();
  char buf[256];
  std::snprintf(
    buf, sizeof(buf), "%.9g,%.9g,%.9g,%.9g,%.9g,%.9g,%.9g", t.x(), t.y(), t.z(), q.x(), q.y(),
    q.z(), q.w());
  return buf;
}

// One ordered ROS stream of the native lines (#91). Publication order is call order.
class NativeStream
{
public:
  explicit NativeStream(rclcpp::Publisher<std_msgs::msg::String>::SharedPtr pub)
  : pub_(std::move(pub)) {}
  void Publish(const std::string & line)
  {
    std::lock_guard<std::mutex> lock(m_);
    std_msgs::msg::String msg;
    // {"n":<counter>,<rest of the line>}: the adapter detects a lost line by a counter gap.
    msg.data = "{\"n\":" + std::to_string(n_++) + (line.size() > 2 ? "," : "") + line.substr(1);
    try {
      pub_->publish(msg);
    } catch (const std::exception & e) {
      // The JSONL file keeps the line; the adapter sees the gap in "n".
      std::fprintf(stderr, "native stream: publish failed: %s\n", e.what());
    }
  }

private:
  rclcpp::Publisher<std_msgs::msg::String>::SharedPtr pub_;
  std::mutex m_;
  uint64_t n_ = 0;
};

class JsonlFile
{
public:
  explicit JsonlFile(const std::string & path, NativeStream * stream = nullptr)
  : f_(std::fopen(path.c_str(), "w")), stream_(stream)
  {
    if (!f_) {throw std::runtime_error("cannot open " + path);}
  }
  ~JsonlFile() {if (f_) {std::fclose(f_);}}
  void Write(const std::string & line)
  {
    std::lock_guard<std::mutex> lock(m_);
    std::fwrite(line.data(), 1, line.size(), f_);
    std::fputc('\n', f_);
    std::fflush(f_);  // online: a record exists on disk when it is written, not at shutdown
    if (stream_) {stream_->Publish(line);}
  }

private:
  std::FILE * f_;
  NativeStream * stream_;
  std::mutex m_;
};

struct Capture
{
  long seq = -1;
  int64_t stamp_ns = 0;
  long frame_id = -1;
  int session = -1;
  bool has_pose = false;
  ORB_SLAM3::KeyFrame * ref = nullptr;  // ORB-SLAM3 never frees keyframes (Map::clear only detaches)
  Sophus::SE3f Tcr;                     // capture camera relative to its reference keyframe
};

// #151: what the input-gap guard measured for a frame, and whether it starts a new session.
struct Gap
{
  double imu_gap_s = 0;     // largest IMU hole since the last sample given to ORB-SLAM3
  double camera_gap_s = 0;  // since the last frame given to ORB-SLAM3
  bool new_session = false;
  long imu_skipped = 0;     // samples before a long hole, not given to ORB-SLAM3
};

struct Basis
{
  int epoch = 0;
  uint64_t seq = 0;
  ah::NativeEvent change;
};

struct Session
{
  int index = 0;
  std::string uuid;
  long native_map_id = -1;
  uint64_t start_seq = 0;
  std::string reason;
  int previous = -1;
  bool closed = false;
  std::vector<Basis> bases;           // bases[0] is the starting basis (epoch 0)
  uint64_t geometry_seq = 0;          // latest geometry-changing native event
  uint64_t emitted_cut = 0;           // cut of the latest emitted batch
  int revision = 0;                   // number of emitted batches
  int64_t last_batch_steady_ns = 0;
  std::vector<ah::NativeEvent> pending_causes;
  std::map<long, long> frame_to_seq;  // native frame id -> capture sequence

  int BasisAt(uint64_t seq) const
  {
    int e = 0;
    for (const auto & b : bases) {if (b.seq <= seq) {e = b.epoch;}}
    return e;
  }
};

bool IsGeometryEvent(const std::string & k)
{
  static const std::set<std::string> kinds = {
    "local_ba", "local_inertial_ba", "imu_init", "inertial_ba1", "inertial_ba2",
    "inertial_refinement", "scaled_rotation", "loop_sim3_correction", "loop_closed",
    "essential_graph", "essential_graph_4dof", "global_ba", "merge_local_ba",
    "merge_inertial_ba", "merge_essential_graph", "map_merge", "map_merge_inertial",
    "full_inertial_ba_applied", "kf_culled"};
  return kinds.count(k) > 0;
}

bool IsMajorEvent(const std::string & k)
{
  return k != "local_ba" && k != "local_inertial_ba" && k != "kf_culled";
}

}  // namespace

class HistoryProbe : public rclcpp::Node
{
public:
  HistoryProbe()
  : Node("argus_orbslam3_history_probe")
  {
    vocabulary_ = declare_parameter<std::string>("vocabulary", "");
    settings_ = declare_parameter<std::string>("settings", "");
    out_ = declare_parameter<std::string>("output_dir", "");
    uav_id_ = declare_parameter<std::string>("uav_id", "uav_1");
    instance_ = declare_parameter<std::string>("estimator_instance_id", "orbslam3-a");
    const auto left = declare_parameter<std::string>("left_topic", "/uav_1/stereo/left/image_raw");
    const auto right = declare_parameter<std::string>("right_topic", "/uav_1/stereo/right/image_raw");
    const auto imu = declare_parameter<std::string>("imu_topic", "/uav_1/stereo/imu");
    reset_after_s_ = declare_parameter<double>("reset_after_s", -1.0);
    reset_kind_ = declare_parameter<std::string>("reset_kind", "active_map");
    snapshot_lock_ = declare_parameter<bool>("snapshot_lock", true);
    export_period_ms_ = declare_parameter<int>("export_period_ms", 50);
    min_batch_interval_ms_ = declare_parameter<int>("min_batch_interval_ms", 200);
    max_pending_pairs_ = declare_parameter<int>("max_pending_pairs", 4);
    // Diagnostic only: hold each history read open this long (between reading the anchors and
    // reconstructing the captures) so that concurrent pose writes, if any, overlap the read.
    snapshot_stretch_ms_ = declare_parameter<int>("snapshot_stretch_ms", 0);
    idle_stop_s_ = declare_parameter<double>("idle_stop_s", 5.0);
    // #151: the longest IMU hole that continues in the same map (owner decision, 0.5 s), and
    // the wall time without a stereo pair after which the gap is reported as lost.
    max_imu_gap_s_ = declare_parameter<double>("max_imu_gap_s", 0.5);
    gap_report_s_ = declare_parameter<double>("gap_report_s", 0.5);
    const auto native_topic = declare_parameter<std::string>("native_topic", "/orbslam3/argus_native");
    // System::Reset() (full Atlas reset) segfaults in stereo-inertial mode (M3-ORB01 reset-full-1).
    // It is refused unless explicitly requested as that diagnostic.
    const bool diagnostic_full_reset = declare_parameter<bool>("diagnostic_full_reset", false);
    if (vocabulary_.empty() || settings_.empty() || out_.empty()) {
      throw std::runtime_error("vocabulary, settings and output_dir are required");
    }
    if (reset_kind_ != "active_map" && !(reset_kind_ == "full" && diagnostic_full_reset)) {
      throw std::runtime_error(
        "reset_kind must be active_map (full needs diagnostic_full_reset: it crashes upstream)");
    }

    if (!native_topic.empty()) {
      // Reliable and transient-local: an adapter that joins late still gets the session start.
      auto qos = rclcpp::QoS(rclcpp::KeepLast(1000)).reliable().transient_local();
      stream_ = std::make_unique<NativeStream>(
        create_publisher<std_msgs::msg::String>(native_topic, qos));
    }
    poses_ = std::make_unique<JsonlFile>(out_ + "/poses.jsonl", stream_.get());
    batches_ = std::make_unique<JsonlFile>(out_ + "/batches.jsonl", stream_.get());
    events_ = std::make_unique<JsonlFile>(out_ + "/events.jsonl", stream_.get());
    snapshots_ = std::make_unique<JsonlFile>(out_ + "/snapshots.jsonl");
    resources_ = std::make_unique<JsonlFile>(out_ + "/resources.jsonl", stream_.get());

    const auto t0 = Clock::now();
    slam_ = std::make_unique<ORB_SLAM3::System>(
      vocabulary_, settings_, ORB_SLAM3::System::IMU_STEREO, false);
    {
      std::ostringstream o;
      o << "{\"type\":\"probe_start\",\"wall_ns\":" << WallNs() << ",\"init_ms\":" << MsSince(t0)
        << ",\"snapshot_lock\":" << (snapshot_lock_ ? "true" : "false")
        << ",\"reset_after_s\":" << reset_after_s_ << ",\"reset_kind\":\"" << reset_kind_
        << "\",\"export_period_ms\":" << export_period_ms_
        << ",\"min_batch_interval_ms\":" << min_batch_interval_ms_
        << ",\"max_pending_pairs\":" << max_pending_pairs_
        << ",\"snapshot_stretch_ms\":" << snapshot_stretch_ms_ << ",\"max_imu_gap_s\":"
        << max_imu_gap_s_ << ",\"gap_report_s\":" << gap_report_s_ << ",\"uav_id\":\"" << uav_id_
        << "\",\"estimator_instance_id\":\"" << instance_ << "\"}";
      events_->Write(o.str());
    }
    {
      std::lock_guard<std::mutex> lock(state_);
      IngestLocked();  // the Atlas created the first map in the System constructor
    }

    auto qos_img = rclcpp::QoS(rclcpp::KeepLast(50)).reliable();
    auto qos_imu = rclcpp::QoS(rclcpp::KeepLast(2000)).reliable();
    sub_left_ = create_subscription<sensor_msgs::msg::Image>(
      left, qos_img, [this](sensor_msgs::msg::Image::ConstSharedPtr m) {OnImage(m, true);});
    sub_right_ = create_subscription<sensor_msgs::msg::Image>(
      right, qos_img, [this](sensor_msgs::msg::Image::ConstSharedPtr m) {OnImage(m, false);});
    sub_imu_ = create_subscription<sensor_msgs::msg::Imu>(
      imu, qos_imu, [this](sensor_msgs::msg::Imu::ConstSharedPtr m) {OnImu(m);});

    worker_ = std::thread([this] {ProcessLoop();});
    exporter_ = std::thread([this] {ExportLoop();});
    monitor_ = std::thread([this] {MonitorLoop();});
    RCLCPP_INFO(get_logger(), "ORB-SLAM3 ready (%.1f s); writing to %s", MsSince(t0) / 1000, out_.c_str());
  }

  bool Finished() const {return finished_.load();}

  void Stop()
  {
    running_ = false;
    cv_.notify_all();
    if (worker_.joinable()) {worker_.join();}
    if (exporter_.joinable()) {exporter_.join();}
    Finish();
    if (monitor_.joinable()) {monitor_.join();}
  }

private:
  // ---------------------------------------------------------------- input buffering
  void OnImage(const sensor_msgs::msg::Image::ConstSharedPtr & m, bool is_left)
  {
    const int64_t t = StampNs(m->header.stamp);
    std::lock_guard<std::mutex> lock(in_);
    (is_left ? left_in_ : right_in_)++;
    (is_left ? left_ : right_)[t] = m;
    latest_input_ns_ = std::max(latest_input_ns_, t);
    last_input_steady_ = Clock::now();
    got_input_ = true;
    cv_.notify_all();
  }

  void OnImu(const sensor_msgs::msg::Imu::ConstSharedPtr & m)
  {
    const int64_t t = StampNs(m->header.stamp);
    std::lock_guard<std::mutex> lock(in_);
    imu_.push_back(m);
    imu_latest_ns_ = std::max(imu_latest_ns_, t);
    latest_input_ns_ = std::max(latest_input_ns_, t);
    last_input_steady_ = Clock::now();
    got_input_ = true;
    cv_.notify_all();
  }

  int64_t LatestInputNs()
  {
    std::lock_guard<std::mutex> lock(in_);
    return latest_input_ns_;
  }

  // ---------------------------------------------------------------- tracking
  void ProcessLoop()
  {
    while (running_) {
      sensor_msgs::msg::Image::ConstSharedPtr l, r;
      std::vector<ORB_SLAM3::IMU::Point> imu;
      int64_t t = 0;
      int pending = 0;
      double imu_wait_ms = 0;
      Gap gap;
      std::string withhold, silent_report;
      {
        std::unique_lock<std::mutex> lock(in_);
        cv_.wait_for(lock, std::chrono::milliseconds(100));
        if (!running_) {break;}
        // Complete stereo pairs (identical stamps on both cameras).
        std::vector<int64_t> pairs;
        for (const auto & kv : left_) {if (right_.count(kv.first)) {pairs.push_back(kv.first);}}
        if (pairs.empty()) {
          if (got_input_) {
            const auto now = Clock::now();
            if (std::chrono::duration<double>(now - last_input_steady_).count() > idle_stop_s_) {
              idle_ = true;
            }
            const double silent = std::chrono::duration<double>(now - last_pair_steady_).count();
            if (silent > gap_report_s_ && fed_ns_ >= 0 && !gap_reported_) {
              std::ostringstream o;
              o << "input gap: no stereo pair for " << std::setprecision(3) << silent << " s (wall)";
              silent_report = o.str();
            }
          }
          if (silent_report.empty()) {continue;}
        } else {
          last_pair_steady_ = Clock::now();
          // Keep up in real time: drop the oldest complete pairs beyond the bound (recorded).
          while (static_cast<int>(pairs.size()) > max_pending_pairs_) {
            const int64_t d = pairs.front();
            pairs.erase(pairs.begin());
            left_.erase(d);
            right_.erase(d);
            dropped_.push_back(d);
          }
          t = pairs.front();
          pending = static_cast<int>(pairs.size()) - 1;
          // Wait (bounded) until the IMU has caught up with the image.
          const auto w0 = Clock::now();
          while (imu_latest_ns_ < t && running_ && MsSince(w0) < 200.0) {
            cv_.wait_for(lock, std::chrono::milliseconds(5));
          }
          imu_wait_ms = MsSince(w0);
          const bool caught_up = imu_latest_ns_ >= t;
          if (!caught_up) {imu_late_++;}
          l = left_[t];
          r = right_[t];
          // Older images without a partner are discarded here: counted, so that every received
          // image is accounted for (tracked, dropped as a pair, or unpaired).
          unpaired_left_ += std::distance(left_.begin(), left_.upper_bound(t)) - 1;
          unpaired_right_ += std::distance(right_.begin(), right_.upper_bound(t)) - 1;
          left_.erase(left_.begin(), left_.upper_bound(t));
          right_.erase(right_.begin(), right_.upper_bound(t));
          // #151: the largest hole in the IMU from the last sample given to ORB-SLAM3 through
          // this frame (to the first sample after it, or to the frame while none has arrived).
          std::vector<int64_t> stamps;
          for (const auto & m : imu_) {
            const int64_t ti = StampNs(m->header.stamp);
            if (ti > t) {break;}
            if (ti > last_imu_used_ns_) {stamps.push_back(ti);}
          }
          int64_t after = t;
          for (const auto & m : imu_) {
            const int64_t ti = StampNs(m->header.stamp);
            if (ti > t) {after = ti; break;}
          }
          int64_t prev = last_imu_used_ns_, hole = 0;
          size_t hole_end = 0;  // index of the first sample after the largest hole
          // ORB-SLAM3 integrates the samples from 1 ms (Tracking::mImuPer) before the previous
          // frame on, and needs two of them (Tracking::PreintegrateIMU).
          long usable = 0;
          for (const int64_t ti : stamps) {usable += ti >= fed_ns_ - 1000000;}
          if (prev >= 0) {
            for (size_t i = 0; i < stamps.size(); i++) {
              if (stamps[i] - prev > hole) {hole = stamps[i] - prev; hole_end = i;}
              prev = stamps[i];
            }
            if (after - prev > hole) {hole = after - prev; hole_end = stamps.size();}
          }
          gap.imu_gap_s = hole * 1e-9;
          gap.camera_gap_s = fed_ns_ >= 0 ? (t - fed_ns_) * 1e-9 : 0.0;
          const bool long_hole = fed_ns_ >= 0 && gap.imu_gap_s > max_imu_gap_s_;
          if (long_hole && !caught_up) {
            withhold = "imu_gap_open";  // the IMU is still missing: wait for it to resume
          } else if (!long_hole && fed_ns_ >= 0 && usable < 2) {
            withhold = "too_few_imu";  // ORB-SLAM3 would dereference a null preintegration
          } else {
            const size_t first = long_hole ? hole_end : 0;  // only the IMU after a long hole
            if (long_hole) {gap.new_session = true;}
            size_t i = 0;
            while (!imu_.empty() && StampNs(imu_.front()->header.stamp) <= t) {
              const auto & m = imu_.front();
              const int64_t ti = StampNs(m->header.stamp);
              if (ti > last_imu_used_ns_) {
                if (i >= first) {
                  imu.emplace_back(
                    m->linear_acceleration.x, m->linear_acceleration.y, m->linear_acceleration.z,
                    m->angular_velocity.x, m->angular_velocity.y, m->angular_velocity.z, ti * 1e-9);
                } else {
                  gap.imu_skipped++;
                }
                i++;
                last_imu_used_ns_ = ti;
              }
              imu_.pop_front();
            }
            fed_ns_ = t;
          }
        }
      }
      for (int64_t d : TakeDropped()) {WriteDropped(d);}
      if (!silent_report.empty()) {
        ReportGap(silent_report);
        continue;
      }
      if (!withhold.empty()) {
        WriteDropped(t, withhold, gap);
        if (withhold == "imu_gap_open") {
          std::ostringstream o;
          o << "input gap: IMU missing for " << std::setprecision(3) << gap.imu_gap_s
            << " s before a stereo pair";
          ReportGap(o.str());
        }
        continue;
      }
      if (gap.new_session) {
        // The loss is reported before the new session even when the gap was too short (or the
        // node too far behind) for the wall-time report.
        std::ostringstream o;
        o << "input gap: IMU missing for " << std::setprecision(3) << gap.imu_gap_s
          << " s, camera " << gap.camera_gap_s << " s";
        ReportGap(o.str());
      }
      Track(l, r, t, imu, pending, imu_wait_ms, gap);
    }
  }

  std::vector<int64_t> TakeDropped()
  {
    std::lock_guard<std::mutex> lock(in_);
    std::vector<int64_t> out;
    out.swap(dropped_);
    return out;
  }

  // A capture not given to ORB-SLAM3: dropped by the bounded queue, or withheld by the
  // input-gap guard (#151, with its reason and the gap it measured).
  void WriteDropped(int64_t t, const std::string & withheld = "", const Gap & gap = Gap())
  {
    const long seq = next_seq_++;
    dropped_total_++;
    std::ostringstream o;
    o << "{\"type\":\"pose\",\"seq\":" << seq << ",\"stamp_ns\":" << t
      << ",\"dropped\":true,\"has_pose\":false";
    if (!withheld.empty()) {
      withheld_++;
      o << ",\"withheld\":\"" << withheld << "\",\"imu_gap_s\":" << gap.imu_gap_s
        << ",\"camera_gap_s\":" << gap.camera_gap_s;
    }
    o << ",\"avail_wall_ns\":" << WallNs() << ",\"avail_sim_ns\":" << LatestInputNs() << "}";
    poses_->Write(o.str());
  }

  // #151: report the tracking state LOST while the input is missing (once per gap). The next
  // tracked frame then reports ORB-SLAM3's own state again.
  void ReportGap(const std::string & reason)
  {
    std::lock_guard<std::mutex> lock(state_);
    if (gap_reported_ || sessions_.empty()) {return;}
    gap_reported_ = true;
    gaps_reported_++;
    std::ostringstream e;
    e << "{\"type\":\"status\",\"seq\":" << next_seq_ << ",\"stamp_ns\":" << LatestInputNs()
      << ",\"from\":\"" << StateName(last_state_) << "\",\"to\":\"LOST\",\"reason\":\"" << reason
      << "\",\"session\":\"" << sessions_[current_session_].uuid << "\",\"wall_ns\":" << WallNs()
      << ",\"avail_sim_ns\":" << LatestInputNs() << "}";
    events_->Write(e.str());
    last_state_ = 4;  // LOST: the next tracked frame reports its state as a change
  }

  void Track(
    const sensor_msgs::msg::Image::ConstSharedPtr & l, const sensor_msgs::msg::Image::ConstSharedPtr & r,
    int64_t t, const std::vector<ORB_SLAM3::IMU::Point> & imu, int pending, double imu_wait_ms,
    const Gap & gap)
  {
    cv::Mat im_l = cv_bridge::toCvCopy(l, "rgb8")->image;
    cv::Mat im_r = cv_bridge::toCvCopy(r, "rgb8")->image;
    if (first_stamp_ns_ < 0) {first_stamp_ns_ = t;}
    const long seq = next_seq_++;
    Capture c;
    c.seq = seq;
    c.stamp_ns = t;
    int state = 0;
    int n_features = 0;
    int n_tracked = 0;
    uint64_t event_seq = 0;
    Sophus::SE3f Tcw;
    double track_ms = 0;
    bool reset_now = false;
    std::string gap_action;
    {
      std::lock_guard<std::mutex> track_lock(track_);
      if (gap.new_session) {
        // #151: ORB-SLAM3's own choice on a timestamp jump (Tracking::Track): keep a map that
        // has its second inertial BA and start a new one, else reset the active map.
        ORB_SLAM3::Map * map = slam_->GetAtlas()->GetCurrentMap();
        if (map && map->isImuInitialized() && map->GetIniertialBA2()) {
          slam_->GetTracker()->CreateMapInAtlas();
          gap_action = "new_map";
        } else {
          slam_->ResetActiveMap();  // applied by TrackStereo before this frame
          gap_action = "reset_active_map";
        }
      }
      if (reset_after_s_ >= 0 && !reset_done_ && (t - first_stamp_ns_) * 1e-9 >= reset_after_s_) {
        reset_now = true;
        reset_done_ = true;
        if (reset_kind_ == "full") {slam_->Reset();} else {slam_->ResetActiveMap();}
      }
      ORB_SLAM3::Tracking * tr = slam_->GetTracker();
      const size_t before = tr->mlRelativeFramePoses.size();
      const auto t0 = Clock::now();
      Tcw = slam_->TrackStereo(im_l, im_r, t * 1e-9, imu);
      track_ms = MsSince(t0);
      state = tr->mState;
      n_features = tr->mCurrentFrame.N;
      for (ORB_SLAM3::MapPoint * mp : tr->mCurrentFrame.mvpMapPoints) {if (mp) {n_tracked++;}}
      // A pose was stored for this frame (OK or RECENTLY_LOST), relative to its reference KF.
      if (tr->mlRelativeFramePoses.size() > before && !tr->mlpReferences.empty() &&
        tr->mnArgusTrackedFrameId == static_cast<long>(tr->mCurrentFrame.mnId))
      {
        c.has_pose = true;
        c.Tcr = tr->mlRelativeFramePoses.back();
        c.ref = tr->mlpReferences.back();
        c.frame_id = static_cast<long>(tr->mCurrentFrame.mnId);
        event_seq = tr->mnArgusEventSeqAtTrack;
      } else {
        c.frame_id = static_cast<long>(tr->mCurrentFrame.mnId);
        event_seq = ah::LastSeq();
      }
    }
    std::ostringstream o;
    int basis = 0;
    int pose_revision = 0;
    std::string session_uuid;
    processed_++;
    {
      // The pose line is written under state_, as every history read is: it is therefore
      // published before any batch that contains this capture (#91 ordering).
      std::lock_guard<std::mutex> lock(state_);
      IngestLocked();
      if (gap.imu_gap_s > 0.1 || gap.new_session || gap_reported_) {
        // #151: every input gap the guard saw, and what it did.
        std::ostringstream e;
        e << "{\"type\":\"input_gap\",\"seq\":" << seq << ",\"stamp_ns\":" << t
          << ",\"imu_gap_s\":" << gap.imu_gap_s << ",\"camera_gap_s\":" << gap.camera_gap_s
          << ",\"imu_skipped\":" << gap.imu_skipped << ",\"action\":\""
          << (gap_action.empty() ? "same_map" : gap_action) << "\",\"max_imu_gap_s\":"
          << max_imu_gap_s_ << ",\"wall_ns\":" << WallNs() << "}";
        events_->Write(e.str());
        if (gap_action.empty()) {gaps_same_map_++;} else {gaps_new_session_++;}
      }
      gap_reported_ = false;
      if (reset_now) {
        std::ostringstream e;
        e << "{\"type\":\"probe_reset_request\",\"kind\":\"" << reset_kind_ << "\",\"seq\":" << seq
          << ",\"stamp_ns\":" << t << ",\"wall_ns\":" << WallNs() << "}";
        events_->Write(e.str());
      }
      c.session = SessionAt(event_seq);
      Session & s = sessions_[c.session];
      basis = s.BasisAt(event_seq);
      pose_revision = s.revision;
      session_uuid = s.uuid;
      if (c.frame_id >= 0) {s.frame_to_seq[c.frame_id] = seq;}
      captures_.push_back(c);
      if (state != last_state_) {
        std::ostringstream e;
        e << "{\"type\":\"status\",\"seq\":" << seq << ",\"stamp_ns\":" << t << ",\"from\":\""
          << StateName(last_state_) << "\",\"to\":\"" << StateName(state) << "\",\"session\":\""
          << s.uuid << "\",\"wall_ns\":" << WallNs() << "}";
        events_->Write(e.str());
        last_state_ = state;
      }
      o << "{\"type\":\"pose\",\"seq\":" << seq << ",\"stamp_ns\":" << t << ",\"frame_id\":" << c.frame_id
        << ",\"state\":\"" << StateName(state) << "\",\"has_pose\":" << (c.has_pose ? "true" : "false")
        << ",\"session\":\"" << session_uuid << "\",\"session_index\":" << c.session
        << ",\"basis\":" << basis << ",\"event_seq\":" << event_seq
        << ",\"pose_revision\":" << pose_revision;
      if (c.has_pose) {
        o << ",\"ref_kf\":" << c.ref->mnId << ",\"ref_kf_frame\":" << c.ref->mnFrameId
          << ",\"T_map_cam\":[" << PoseJson(Tcw) << "]";
      }
      o << ",\"avail_wall_ns\":" << WallNs() << ",\"avail_steady_ns\":" << SteadyNs()
        << ",\"avail_sim_ns\":" << LatestInputNs() << ",\"track_ms\":" << track_ms << ",\"features\":" << n_features
        << ",\"tracked_points\":" << n_tracked << ",\"imu_n\":" << imu.size()
        << ",\"imu_wait_ms\":" << imu_wait_ms << ",\"pending_pairs\":" << pending << "}";
      poses_->Write(o.str());
    }
  }

  // ---------------------------------------------------------------- sessions and events
  int SessionAt(uint64_t seq) const
  {
    int idx = 0;
    for (const auto & s : sessions_) {if (s.start_seq <= seq) {idx = s.index;}}
    return idx;
  }

  int CurrentSessionFor(long map_id) const
  {
    for (auto it = sessions_.rbegin(); it != sessions_.rend(); ++it) {
      if (!it->closed && it->native_map_id == map_id) {return it->index;}
    }
    return -1;
  }

  void StartSession(const ah::NativeEvent & ev, const std::string & reason)
  {
    Session s;
    s.index = static_cast<int>(sessions_.size());
    s.uuid = Uuid4();
    s.native_map_id = ev.map_id;
    s.start_seq = ev.seq;
    s.reason = reason;
    s.previous = sessions_.empty() ? -1 : current_session_;
    Basis b;
    b.epoch = 0;
    b.seq = ev.seq;
    s.bases.push_back(b);
    if (s.previous >= 0) {sessions_[s.previous].closed = true;}
    std::ostringstream o;
    o << "{\"type\":\"session_event\",\"kind\":\"" << reason << "\",\"session\":\"" << s.uuid
      << "\",\"session_index\":" << s.index << ",\"previous\":"
      << (s.previous >= 0 ? "\"" + sessions_[s.previous].uuid + "\"" : std::string("null"))
      << ",\"native_map_id\":" << ev.map_id << ",\"trigger_seq\":" << ev.seq
      << ",\"wall_ns\":" << WallNs() << ",\"avail_sim_ns\":" << LatestInputNs() << "}";
    events_->Write(o.str());
    current_session_ = s.index;
    sessions_.push_back(std::move(s));
  }

  void IngestLocked()
  {
    for (const auto & ev : ah::Drain()) {
      std::ostringstream o;
      o << std::setprecision(9);
      o << "{\"type\":\"native_event\",\"seq\":" << ev.seq << ",\"kind\":\"" << ev.kind
        << "\",\"map_id\":" << ev.map_id << ",\"other_map_id\":" << ev.other_map_id
        << ",\"kf_id\":" << ev.kf_id << ",\"parent_kf_id\":" << ev.parent_kf_id
        << ",\"steady_ns\":" << ev.steady_ns << ",\"ingest_wall_ns\":" << WallNs();
      if (ev.has_transform) {
        o << ",\"rotation\":[";
        for (int i = 0; i < 9; i++) {o << (i ? "," : "") << ev.rotation[i];}
        o << "],\"translation\":[" << ev.translation[0] << "," << ev.translation[1] << ","
          << ev.translation[2] << "],\"scale\":" << ev.scale;
      }
      o << "}";
      events_->Write(o.str());

      if (ev.kind == "map_created") {
        StartSession(ev, sessions_.empty() ? "start" : "new_map");
        continue;
      }
      if (ev.kind == "map_cleared") {
        if (!sessions_.empty() && sessions_[current_session_].native_map_id == ev.map_id) {
          StartSession(ev, "reset");
        }
        continue;
      }
      if (ev.kind == "map_changed") {
        if (!sessions_.empty() && sessions_[current_session_].native_map_id != ev.map_id) {
          const int idx = CurrentSessionFor(ev.map_id);
          if (idx >= 0) {current_session_ = idx;} else {StartSession(ev, "map_changed");}
        }
        continue;
      }
      const int idx = CurrentSessionFor(ev.map_id);
      if (idx < 0) {continue;}
      Session & s = sessions_[idx];
      if (ev.kind == "scaled_rotation") {
        Basis b;
        b.epoch = static_cast<int>(s.bases.size());
        b.seq = ev.seq;
        b.change = ev;
        s.bases.push_back(b);
        std::ostringstream e;
        e << "{\"type\":\"session_event\",\"kind\":\"rebase\",\"session\":\"" << s.uuid
          << "\",\"session_index\":" << s.index << ",\"basis_from\":" << b.epoch - 1
          << ",\"basis_to\":" << b.epoch << ",\"trigger_seq\":" << ev.seq << ",\"scale\":" << ev.scale
          << ",\"wall_ns\":" << WallNs() << ",\"avail_sim_ns\":" << LatestInputNs() << "}";
        events_->Write(e.str());
      }
      if (ev.kind == "map_merge" || ev.kind == "map_merge_inertial") {
        const int other = CurrentSessionFor(ev.other_map_id);
        std::ostringstream e;
        e << "{\"type\":\"session_event\",\"kind\":\"merge\",\"session\":\"" << s.uuid
          << "\",\"session_index\":" << s.index << ",\"previous\":"
          << (other >= 0 ? "\"" + sessions_[other].uuid + "\"" : std::string("null"))
          << ",\"other_map_id\":" << ev.other_map_id << ",\"trigger_seq\":" << ev.seq
          << ",\"wall_ns\":" << WallNs() << "}";
        events_->Write(e.str());
      }
      if (IsGeometryEvent(ev.kind)) {
        s.geometry_seq = ev.seq;
        s.pending_causes.push_back(ev);
      }
    }
  }

  // ---------------------------------------------------------------- history export
  void ExportLoop()
  {
    while (running_) {
      std::this_thread::sleep_for(std::chrono::milliseconds(export_period_ms_));
      Snapshot(false, false);
    }
  }

  // Reads one complete history of a map session (by default the current one). Returns true if
  // a batch was written.
  bool Snapshot(bool force, bool post_shutdown, ORB_SLAM3::Map * target = nullptr, int target_session = -1)
  {
    std::lock_guard<std::mutex> track_lock(track_);  // no TrackStereo (resets/new maps) meanwhile
    ORB_SLAM3::Atlas * atlas = slam_->GetAtlas();
    ORB_SLAM3::Map * map = target ? target : atlas->GetCurrentMap();
    if (!map) {return false;}
    const auto w0 = Clock::now();
    std::unique_lock<std::mutex> map_lock(map->mMutexMapUpdate, std::defer_lock);
    if (snapshot_lock_) {map_lock.lock();}
    const double wait_ms = MsSince(w0);
    if (!target && atlas->GetCurrentMap() != map) {return false;}  // a merge switched maps; retry
    const uint64_t writes0 = ah::KeyFramePoseWrites().load();
    const uint64_t cut = ah::LastSeq();
    std::lock_guard<std::mutex> state_lock(state_);
    IngestLocked();
    Session & s = sessions_[target_session >= 0 ? target_session : current_session_];
    if (s.native_map_id != static_cast<long>(map->GetId())) {return false;}
    const int64_t now = SteadyNs();
    const bool due = s.geometry_seq > s.emitted_cut;
    bool major = false;
    for (const auto & ev : s.pending_causes) {major = major || IsMajorEvent(ev.kind);}
    const bool rate_ok = (now - s.last_batch_steady_ns) >= min_batch_interval_ms_ * 1000000LL;
    snapshot_attempts_++;
    if (!force && !(due && (major || rate_ok))) {return false;}

    const auto r0 = Clock::now();
    std::ostringstream anchors, caps, culled, unresolved;
    int n_anchor = 0, n_caps = 0, n_culled = 0, n_unres = 0, n_native = 0;
    std::map<long, ORB_SLAM3::KeyFrame *> culled_kfs;
    const auto kfs = map->GetAllKeyFrames();
    for (ORB_SLAM3::KeyFrame * kf : kfs) {
      if (kf->isBad()) {continue;}
      const auto it = s.frame_to_seq.find(static_cast<long>(kf->mnFrameId));
      anchors << (n_anchor++ ? "," : "") << "[" << kf->mnId << "," << kf->mnFrameId << ","
              << (it == s.frame_to_seq.end() ? -1 : it->second) << "," << PoseJson(kf->GetPose()) << "]";
    }
    if (snapshot_stretch_ms_ > 0 && !post_shutdown) {
      std::this_thread::sleep_for(std::chrono::milliseconds(snapshot_stretch_ms_));
    }
    for (const Capture & c : captures_) {
      if (c.session != s.index) {continue;}
      if (!c.has_pose) {
        unresolved << (n_unres++ ? "," : "") << "[" << c.seq << ",\"no_pose\"]";
        continue;
      }
      ORB_SLAM3::KeyFrame * p = c.ref;
      Sophus::SE3f T = c.Tcr;
      int chain = 0;
      while (p && p->isBad()) {
        culled_kfs[static_cast<long>(p->mnId)] = p;
        T = T * p->mTcp;  // ORB-SLAM3's own rule (System::SaveTrajectoryEuRoC)
        p = p->GetParent();
        chain++;
      }
      if (!p) {
        unresolved << (n_unres++ ? "," : "") << "[" << c.seq << ",\"anchor_lost\"]";
        continue;
      }
      if (p->GetMap() != map) {
        unresolved << (n_unres++ ? "," : "") << "[" << c.seq << ",\"anchor_not_in_map\"]";
        continue;
      }
      const auto it = s.frame_to_seq.find(static_cast<long>(p->mnFrameId));
      const long anchor_seq = it == s.frame_to_seq.end() ? -1 : it->second;
      if (anchor_seq == c.seq && chain == 0) {n_native++;}
      caps << (n_caps++ ? "," : "") << "[" << c.seq << "," << c.stamp_ns << "," << p->mnId << ","
           << anchor_seq << "," << chain << "," << PoseJson(T * p->GetPose()) << "]";
    }
    for (const auto & kv : culled_kfs) {
      // A culled keyframe traversed by some capture's ancestry, and its own capture.
      const auto it = s.frame_to_seq.find(static_cast<long>(kv.second->mnFrameId));
      const long cseq = it == s.frame_to_seq.end() ? -1 : it->second;
      ORB_SLAM3::KeyFrame * parent = kv.second->GetParent();
      culled << (n_culled++ ? "," : "") << "[" << kv.first << "," << cseq << ","
             << (parent ? static_cast<long>(parent->mnId) : -1L) << "]";
    }
    const double read_ms = MsSince(r0);
    const uint64_t writes1 = ah::KeyFramePoseWrites().load();
    const bool coherent = writes0 == writes1;
    const int basis = s.BasisAt(cut);

    std::ostringstream snap;
    snap << "{\"type\":\"snapshot\",\"session\":\"" << s.uuid << "\",\"cut_seq\":" << cut
         << ",\"locked\":" << (snapshot_lock_ ? "true" : "false") << ",\"lock_wait_ms\":" << wait_ms
         << ",\"read_ms\":" << read_ms << ",\"pose_writes_before\":" << writes0
         << ",\"pose_writes_after\":" << writes1 << ",\"coherent\":" << (coherent ? "true" : "false")
         << ",\"emitted\":" << (coherent ? "true" : "false") << ",\"post_shutdown\":"
         << (post_shutdown ? "true" : "false") << ",\"wall_ns\":" << WallNs() << "}";
    snapshots_->Write(snap.str());
    if (!coherent) {
      rejected_++;
      return false;  // a keyframe pose changed while reading: not one coherent state; retry
    }

    s.revision++;
    std::ostringstream o;
    o << std::setprecision(12);
    o << "{\"type\":\"batch\",\"session\":\"" << s.uuid << "\",\"session_index\":" << s.index
      << ",\"revision\":" << s.revision << ",\"cut_seq\":" << cut << ",\"basis\":" << basis
      << ",\"native_map_id\":" << map->GetId() << ",\"final\":" << (force ? "true" : "false")
      << ",\"post_shutdown\":" << (post_shutdown ? "true" : "false")
      << ",\"avail_wall_ns\":" << WallNs() << ",\"avail_steady_ns\":" << SteadyNs()
      << ",\"avail_sim_ns\":" << LatestInputNs() << ",\"snapshot\":{\"locked\":" << (snapshot_lock_ ? "true" : "false")
      << ",\"lock_wait_ms\":" << wait_ms << ",\"read_ms\":" << read_ms
      << ",\"pose_writes_before\":" << writes0 << ",\"pose_writes_after\":" << writes1 << "}"
      << ",\"map\":{\"change_idx\":" << map->GetMapChangeIndex()
      << ",\"big_change_idx\":" << map->GetLastBigChangeIdx()
      << ",\"imu_initialized\":" << (map->isImuInitialized() ? "true" : "false")
      << ",\"inertial_ba1\":" << (map->GetIniertialBA1() ? "true" : "false")
      << ",\"inertial_ba2\":" << (map->GetIniertialBA2() ? "true" : "false")
      << ",\"keyframes\":" << n_anchor << "},\"cause_events\":[";
    int k = 0;
    for (const auto & ev : s.pending_causes) {
      if (ev.seq > cut) {continue;}
      o << (k++ ? "," : "") << "[" << ev.seq << ",\"" << ev.kind << "\"," << ev.kf_id << "]";
    }
    o << "],\"counts\":{\"captures\":" << n_caps << ",\"native\":" << n_native
      << ",\"unresolved\":" << n_unres << ",\"culled_anchors\":" << n_culled << "}"
      << ",\"anchors\":[" << anchors.str() << "],\"captures\":[" << caps.str()
      << "],\"culled\":[" << culled.str() << "],\"unresolved\":[" << unresolved.str() << "]}";
    batches_->Write(o.str());
    std::vector<ah::NativeEvent> keep;
    for (const auto & ev : s.pending_causes) {if (ev.seq > cut) {keep.push_back(ev);}}
    s.pending_causes.swap(keep);
    s.emitted_cut = cut;
    s.last_batch_steady_ns = now;
    batches_total_++;
    return true;
  }

  // ---------------------------------------------------------------- resources
  void MonitorLoop()
  {
    const long hz = sysconf(_SC_CLK_TCK);
    double last_cpu = -1;
    auto last_t = Clock::now();
    while (!monitor_stop_) {
      std::this_thread::sleep_for(std::chrono::seconds(1));
      double cpu_s = 0;
      {
        std::ifstream f("/proc/self/stat");
        std::string s;
        std::getline(f, s);
        const auto rp = s.rfind(')');
        std::istringstream is(s.substr(rp + 2));
        std::string tok;
        unsigned long long ut = 0, st = 0;
        for (int i = 3; i <= 15; i++) {
          is >> tok;
          if (i == 14) {ut = std::stoull(tok);}
          if (i == 15) {st = std::stoull(tok);}
        }
        cpu_s = static_cast<double>(ut + st) / hz;
      }
      long rss_kb = 0, hwm_kb = 0, threads = 0;
      {
        std::ifstream f("/proc/self/status");
        std::string line;
        while (std::getline(f, line)) {
          if (line.rfind("VmRSS:", 0) == 0) {rss_kb = std::stol(line.substr(6));}
          if (line.rfind("VmHWM:", 0) == 0) {hwm_kb = std::stol(line.substr(6));}
          if (line.rfind("Threads:", 0) == 0) {threads = std::stol(line.substr(8));}
        }
      }
      const auto now = Clock::now();
      const double dt = std::chrono::duration<double>(now - last_t).count();
      const double pct = last_cpu < 0 ? 0.0 : 100.0 * (cpu_s - last_cpu) / dt;
      last_cpu = cpu_s;
      last_t = now;
      size_t imu_q = 0, img_l = 0, img_r = 0;
      {
        std::lock_guard<std::mutex> lock(in_);
        imu_q = imu_.size();
        img_l = left_.size();
        img_r = right_.size();
      }
      std::ostringstream o;
      o << "{\"type\":\"resources\",\"wall_ns\":" << WallNs() << ",\"cpu_pct\":" << pct
        << ",\"cpu_s\":" << cpu_s << ",\"rss_mb\":" << rss_kb / 1024.0 << ",\"hwm_mb\":"
        << hwm_kb / 1024.0 << ",\"threads\":" << threads << ",\"processed\":" << processed_.load()
        << ",\"dropped_pairs\":" << dropped_total_.load() << ",\"imu_late\":" << imu_late_.load()
        << ",\"withheld\":" << withheld_.load()
        << ",\"batches\":" << batches_total_.load() << ",\"snapshot_attempts\":"
        << snapshot_attempts_.load() << ",\"snapshots_rejected\":" << rejected_.load()
        << ",\"queue_imu\":" << imu_q << ",\"queue_left\":" << img_l << ",\"queue_right\":" << img_r
        << ",\"left_in\":" << left_in_.load() << ",\"right_in\":" << right_in_.load()
        << ",\"unpaired_left\":" << unpaired_left_.load() << ",\"unpaired_right\":"
        << unpaired_right_.load() << ",\"avail_sim_ns\":" << LatestInputNs() << "}";
      resources_->Write(o.str());
      if (idle_ && running_) {
        RCLCPP_INFO(get_logger(), "input idle for %.1f s; finishing", idle_stop_s_);
        finished_ = true;
      }
    }
  }

  void Finish()
  {
    if (finish_done_) {return;}
    finish_done_ = true;
    // Last online history, then shut ORB-SLAM3 down and compare with its own trajectory export.
    bool last_online = false, post = false;
    for (int i = 0; i < 200 && !last_online; i++) {
      last_online = Snapshot(true, false);
      if (!last_online) {std::this_thread::sleep_for(std::chrono::milliseconds(10));}
    }
    const auto t0 = Clock::now();
    slam_->Shutdown();
    const double shutdown_ms = MsSince(t0);
    // After shutdown, the final history of every map still in the Atlas (its latest session).
    for (ORB_SLAM3::Map * m : slam_->GetAtlas()->GetAllMaps()) {
      int idx = -1;
      {
        std::lock_guard<std::mutex> lock(state_);
        for (const auto & sess : sessions_) {
          if (sess.native_map_id == static_cast<long>(m->GetId())) {idx = sess.index;}
        }
      }
      if (idx < 0) {continue;}
      bool ok = false;
      for (int i = 0; i < 20 && !ok; i++) {ok = Snapshot(true, true, m, idx);}
      post = post || ok;
    }
    // ORB-SLAM3's exporters index the first keyframe of the largest map without checking that
    // one exists, so they are only called when some map has keyframes.
    size_t max_kfs = 0;
    for (ORB_SLAM3::Map * m : slam_->GetAtlas()->GetAllMaps()) {
      max_kfs = std::max(max_kfs, m->GetAllKeyFrames().size());
    }
    if (max_kfs > 0) {
      slam_->SaveTrajectoryEuRoC(out_ + "/native_frames_euroc.txt");
      slam_->SaveKeyFrameTrajectoryEuRoC(out_ + "/native_keyframes_euroc.txt");
    }
    {
      std::lock_guard<std::mutex> lock(state_);
      IngestLocked();
    }
    size_t pending_left = 0, pending_right = 0;
    {
      std::lock_guard<std::mutex> lock(in_);
      pending_left = left_.size();
      pending_right = right_.size();
    }
    std::ostringstream o;
    o << "{\"type\":\"probe_end\",\"wall_ns\":" << WallNs() << ",\"shutdown_ms\":" << shutdown_ms
      << ",\"left_in\":" << left_in_.load() << ",\"right_in\":" << right_in_.load()
      << ",\"unpaired_left\":" << unpaired_left_.load() << ",\"unpaired_right\":"
      << unpaired_right_.load() << ",\"pending_left\":" << pending_left
      << ",\"pending_right\":" << pending_right
      << ",\"processed\":" << processed_.load() << ",\"dropped_pairs\":" << dropped_total_.load()
      << ",\"withheld\":" << withheld_.load() << ",\"gaps_reported\":" << gaps_reported_.load()
      << ",\"gaps_same_map\":" << gaps_same_map_.load() << ",\"gaps_new_session\":"
      << gaps_new_session_.load()
      << ",\"batches\":" << batches_total_.load() << ",\"snapshot_attempts\":"
      << snapshot_attempts_.load() << ",\"snapshots_rejected\":" << rejected_.load()
      << ",\"final_online_batch\":" << (last_online ? "true" : "false")
      << ",\"post_shutdown_batch\":" << (post ? "true" : "false") << "}";
    events_->Write(o.str());
    monitor_stop_ = true;
  }

  // parameters
  std::string vocabulary_, settings_, out_, uav_id_, instance_, reset_kind_;
  double reset_after_s_ = -1, idle_stop_s_ = 5, max_imu_gap_s_ = 0.5, gap_report_s_ = 0.5;
  bool snapshot_lock_ = true;
  int export_period_ms_ = 50, min_batch_interval_ms_ = 200, max_pending_pairs_ = 4;
  int snapshot_stretch_ms_ = 0;

  std::unique_ptr<ORB_SLAM3::System> slam_;
  std::unique_ptr<NativeStream> stream_;
  std::unique_ptr<JsonlFile> poses_, batches_, events_, snapshots_, resources_;
  rclcpp::Subscription<sensor_msgs::msg::Image>::SharedPtr sub_left_, sub_right_;
  rclcpp::Subscription<sensor_msgs::msg::Imu>::SharedPtr sub_imu_;

  // input
  std::mutex in_;
  std::condition_variable cv_;
  std::map<int64_t, sensor_msgs::msg::Image::ConstSharedPtr> left_, right_;
  std::deque<sensor_msgs::msg::Imu::ConstSharedPtr> imu_;
  std::vector<int64_t> dropped_;
  int64_t imu_latest_ns_ = -1, latest_input_ns_ = 0, last_imu_used_ns_ = -1, first_stamp_ns_ = -1;
  Clock::time_point last_input_steady_ = Clock::now();
  Clock::time_point last_pair_steady_ = Clock::now();
  int64_t fed_ns_ = -1;  // stamp of the last frame given to ORB-SLAM3 (#151)
  bool got_input_ = false;

  // tracking/export state
  std::mutex track_;  // held around TrackStereo and around every snapshot
  std::mutex state_;  // sessions_, captures_
  std::vector<Session> sessions_;
  std::vector<Capture> captures_;
  int current_session_ = 0;
  long next_seq_ = 0;
  int last_state_ = -2;
  bool reset_done_ = false, finish_done_ = false;
  bool gap_reported_ = false;  // a LOST report is standing for the current input gap (#151)

  std::atomic<bool> running_{true}, idle_{false}, finished_{false}, monitor_stop_{false};
  std::atomic<long> processed_{0}, dropped_total_{0}, imu_late_{0}, batches_total_{0};
  std::atomic<long> snapshot_attempts_{0}, rejected_{0};
  std::atomic<long> left_in_{0}, right_in_{0}, unpaired_left_{0}, unpaired_right_{0};
  std::atomic<long> withheld_{0}, gaps_reported_{0}, gaps_same_map_{0}, gaps_new_session_{0};
  std::thread worker_, exporter_, monitor_;
};

std::atomic<bool> g_stop{false};

void OnSignal(int) {g_stop = true;}

int main(int argc, char ** argv)
{
  // SIGINT/SIGTERM only set a flag, so the ROS context stays valid while Stop() reads and
  // publishes the final histories (#91: a live run is stopped by a signal).
  rclcpp::init(argc, argv, rclcpp::InitOptions(), rclcpp::SignalHandlerOptions::None);
  std::signal(SIGINT, OnSignal);
  std::signal(SIGTERM, OnSignal);
  auto node = std::make_shared<HistoryProbe>();
  rclcpp::executors::SingleThreadedExecutor exec;
  exec.add_node(node);
  while (rclcpp::ok() && !node->Finished() && !g_stop) {
    exec.spin_some(std::chrono::milliseconds(20));
  }
  node->Stop();
  rclcpp::shutdown();
  return 0;
}

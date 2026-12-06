# One normalized SLAM record (docs/slam-interface.md) from any SLAM adapter.
#
# payload_json is the record itself: the JSON of one argus_contracts.observations model
# (EstimatorDeclaration, PoseSample, PoseRevisionBatch, SessionEvent or
# EstimatorMeasurement). Its JSON Schema in packages/contracts/schemas/ is the only schema
# source, so this message never duplicates or reinterprets record fields. The other fields
# are routing copies of values inside the record, for consumers that filter before parsing.
# Nothing here names an estimator: Spatial Memory never branches on ORB/VINS/Kimera.
#
# Topics, per UAV:
#   /<uav_ros_name>/slam/records      reliable, keep last 1000: every record, in sequence order
#   /<uav_ros_name>/slam/declaration  reliable, transient local, depth 1: the latest declaration
# The run folder's records.jsonl holds the same records, append-only (see argus_slam.runlog).

string SCHEMA_V1=argus-slam-record/v1

string RECORD_ESTIMATOR_DECLARATION=estimator_declaration
string RECORD_POSE_SAMPLE=pose_sample
string RECORD_POSE_REVISION_BATCH=pose_revision_batch
string RECORD_SESSION_EVENT=session_event
string RECORD_ESTIMATOR_MEASUREMENT=estimator_measurement

string schema                 # SCHEMA_V1
string record_type            # one of the RECORD_* constants
uint64 sequence               # durable producer sequence: record.metadata.sequence
string uav_id                 # e.g. uav-1
string estimator_instance_id  # e.g. vins-fusion-a
string map_session_id         # UUID of the record's map session; empty for a declaration
int64 simulation_time_ns      # record.metadata.simulation_time_ns
string payload_json           # the record, as compact JSON

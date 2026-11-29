# fairino/Robot.py - High Level Overview

`fairino/Robot.py` is a Python SDK wrapper for controlling a Fairino robot through XML-RPC, realtime TCP sockets, and auxiliary file/socket channels. Most methods in the `RPC` class normalize parameters, check connection/safety state, and forward the request to the robot controller API.

## Overall Architecture

- XML-RPC on port `20003`: sends robot control commands.
- Realtime TCP on port `20004`: continuously receives robot state packets.
- Text command socket on port `8080`: used by some stop/pause/resume/jog-related commands.
- File transfer on ports `20010`/`20011`: uploads/downloads Lua files, point tables, logs, firmware, and data packages with headers and MD5 checks.
- Most APIs return an `error code`; `0` means success, non-zero means failure.
- `@xmlrpc_timeout` blocks calls when the SDK is disconnected; `@log_call` logs method calls and return values.

## Data Structures And Helpers

- `ROBOT_AUX_STATE`: state of an auxiliary 485 servo/axis.
- `EXT_AXIS_STATUS`: UDP external-axis status, including position, velocity, error, limit, and homing states.
- `WELDING_BREAKOFF_STATE`: welding interruption and arc interruption state.
- `RobotStatePkg`: the main realtime state packet containing program/robot state, error codes, joint/TCP/flange pose, speed, torque, IO, analog values, force sensor data, emergency stop, gripper state, external-axis data, payload, welding state, upgrade state, and active coordinates.
- `BufferedFileHandler`, `LogWriterThread`: buffered/asynchronous logging utilities.
- `calculate_file_md5`: computes MD5 for upload/download validation.
- `RobotError`: shared SDK error-code constants for RPC, sockets, files, Lua, and point tables.

## Main `RPC` Class

`RPC` is the primary SDK class. Initialization creates the XML-RPC proxy, opens the realtime socket, starts a background state-receive thread, and checks controller connectivity.

### Connection And Realtime State

- `__init__`, `connect_to_robot`, `reconnect`, `CloseRPC`: initialize, connect, auto-reconnect, and close SDK resources.
- `robot_state_routine_thread*`: reads binary realtime frames, finds header `0x5A5A`, validates checksum, and parses data into `RobotStatePkg`.
- `GetRobotRealTimeState`: returns the current `RobotStatePkg` snapshot.
- `GetSDKComState`, `GetSafetyCode`: report SDK communication status and safety-stop state.

### Logging

- `LoggerInit`, `setup_logging`, `SetLoggerLevel`: initialize log file output and log filtering level.
- `log_debug/info/warning/error`, `log_call`: logging wrappers and call-tracing decorator.

### Basic Robot Control

- `GetSDKVersion`, `GetControllerIP`: SDK/controller information.
- `Mode`: switches automatic/manual mode.
- `DragTeachSwitch`, `IsInDragTeach`: enables/disables and checks drag-teach mode.
- `RobotEnable`: enables/disables the robot.

### Core Motion

- `StartJOG`, `StopJOG`, `ImmStopJOG`: starts/stops jog motion in joint/base/tool/work-object frames.
- `MoveJ`: joint/PTP motion; computes forward kinematics if Cartesian pose is missing.
- `MoveL`: linear Cartesian motion; computes inverse kinematics if joint pose is missing.
- `MoveC`, `Circle`: circular and full-circle motions.
- `NewSpiral`: spiral motion.
- `MoveCart`: Cartesian point-to-point motion.
- `StopMotion`, `StopMove`, `PauseMotion`, `ResumeMotion`: stop, pause, and resume motion.
- `PointsOffsetEnable/Disable`: enables/disables global point offsets.
- `AngularSpeedStart/End`, `AccSmoothStart/End`, `SingularAvoidStart/End`: controls orientation speed, acceleration smoothing, and singularity avoidance.
- `PtpFIRPlanningStart/End`, `LinArcFIRPlanningStart/End`: enables/disables FIR filtering for PTP/LIN/ARC planning.

### Servo And Torque Control

- `ServoMoveStart/End`: enters/leaves servo mode.
- `ServoJ`: joint-position servo command.
- `ServoCart`: Cartesian pose/increment servo command.
- `ServoJTStart`, `ServoJT`, `ServoJTEnd`: joint torque control.

### Spline And Trajectory

- `SplineStart/PTP/End`, `NewSplineStart/Point/End`: old and new spline motion flows.
- `SetTPDParam`, `SetTPDStart`, `SetWebTPDStop`, `SetTPDDelete`: configure, record, stop, and delete trajectory records.
- `LoadTPD`, `MoveTPD`, `GetTPDStartPose`: load/replay TPD trajectories.
- `LoadTrajectoryJ`, `MoveTrajectoryJ`, `TrajectoryJUpLoad/Delete`: trajectory-J file handling.
- `LoadTrajectoryLA`, `MoveTrajectoryLA`: trajectory look-ahead preprocessing and replay.
- `SetTrajectoryJSpeed`, `SetTrajectoryJForceTorque/Fx/Fy/Fz/Tx/Ty/Tz`: adjusts speed/force/torque during trajectory replay.

### IO

- `SetDO`, `SetToolDO`, `SetAO`, `SetToolAO`: writes control-box/tool digital and analog outputs.
- `GetDI`, `GetToolDI`, `GetAI`, `GetToolAI`, `GetDO`, `GetToolDO`: reads IO, often directly from realtime state.
- `WaitDI`, `WaitMultiDI`, `WaitToolDI`, `WaitAI`, `WaitToolAI`: waits for IO conditions.
- `SetOutputReset*`: configures whether outputs reset on stop/pause.
- `MoveAOStart/Stop`, `MoveToolAOStart/Stop`: maps AO output to TCP speed.

### Coordinates, Tool, Work Object, Payload

- `SetToolPoint`, `ComputeTool`, `SetTcp4RefPoint`, `ComputeTcp4`: teaches and computes TCP with 6-point/4-point methods.
- `SetToolCoord/List`, `GetTCPOffset`, `GetToolCoordWithID`, `GetCurToolCoord`: manages tool coordinates.
- `SetExTCPPoint`, `ComputeExTCF`, `SetExToolCoord/List`: manages external tool coordinates.
- `SetWObjCoordPoint`, `ComputeWObjCoord`, `SetWObjCoord/List`: manages work-object coordinates.
- `ComputeToolCoordWithPoints`, `ComputeWObjCoordWithPoints`: computes coordinates from passed-in point sets.
- `SetLoadWeight`, `SetLoadCoord`, `GetTargetPayload`, `GetTargetPayloadCog`: manages payload weight and center of gravity.
- `SetRobotInstallPos`, `SetRobotInstallAngle`, `GetRobotInstallAngle`: configures robot installation mode and angle.

### Safety, Collision, Limits

- `SetAnticollision`, `SetCollisionStrategy`: sets collision level and post-collision strategy.
- `SetCollisionDetectionMethod`, `SetStaticCollisionOnOff`, `CustomCollisionDetectionStart/End`: controls collision-detection method and thresholds.
- `SetLimitPositive`, `SetLimitNegative`, `GetJointSoftLimitDeg`: configures and reads joint soft limits.
- `ResetAllError`: clears resettable errors.
- `FrictionCompensationOnOff`, `SetFrictionValue_*`: controls joint friction compensation.
- `SetPowerLimit`, `SetTorqueDetectionSwitch`: controls joint power limit and pre-drag torque/load detection.

### State Queries And Kinematics

- `GetActualJointPosDegree/Radian`, `GetActualJointSpeedsDegree`, `GetActualJointAccDegree`: joint position/speed/acceleration.
- `GetActualTCPPose`, `GetActualToolFlangePose`, `GetTargetTCPSpeed`, `GetActualTCPSpeed`: TCP/flange pose and speed.
- `GetInverseKin`, `GetInverseKinRef`, `GetInverseKinHasSolution`, `GetForwardKin`: inverse/forward kinematics.
- `GetJointTorques`, `GetJointDriverTorque`, `GetJointDriverTemperature`: torque and driver temperature.
- `GetRobotMotionDone`, `GetMotionQueueLength`, `GetRobotErrorCode`, `GetRobotEmergencyStopState`, `GetSafetyStopState`: motion, queue, error, emergency, and safety status.
- `GetProgramState`, `GetCurrentLine`, `GetLoadedProgram`, `GetRobotTeachingPoint`: program state and taught-point data.

### Programs, Lua, Point Tables, Files

- `LoadDefaultProgConfig`, `ProgramLoad/Run/Pause/Resume/Stop`: manages Lua/WebApp programs on the controller.
- `PointTableDownLoad/UpLoad/Switch/UpdateLua`: manages point-table databases.
- `LuaDownLoad`, `LuaUpload`, `LuaDelete`, `GetLuaList`: manages Lua files.
- `__FileDownLoad`, `__FileUpLoad`, `__FileDelete`: shared private file-transfer helpers.
- `OpenLuaUpload`, `AxleLuaUpload`: uploads open-protocol/controller/end-effector Lua files.
- `RbLogDownload`, `AllDataSourceDownload`, `DataPackageDownload`: downloads logs, data sources, and backup packages.

### Version, Firmware, Diagnostics

- `GetSoftwareVersion`, `GetSlaveHardVersion`, `GetHardwareversion`, `GetSlaveFirmVersion`, `GetFirmwareVersion`, `GetDHCompensation`: reads version and DH compensation information.
- `SoftwareUpgrade`, `GetSoftwareUpgradeState`: robot software upgrade flow.
- `SetEncoderUpgrade`, `SetJointFirmwareUpgrade`, `SetCtrlFirmwareUpgrade`, `SetEndFirmwareUpgrade`, `JointAllParamUpgrade`, `KernelUpgrade`: encoder/firmware/kernel/config upgrades.
- `SlaveFileWrite`, `SetSysServoBootMode`: writes files to EtherCAT slaves and enters boot mode.
- `GetSlavePortErrCounter`, `SlavePortErrCounterClear`, `RobotMCULogCollect`: diagnostics for slave ports and MCU logs.

### Gripper And Suction

- `GetGripperConfig`, `SetGripperConfig`: reads/configures grippers.
- `ActGripper`, `MoveGripper`, `GetGripperMotionDone`: activates, moves, and checks gripper completion.
- `GetGripperActivateStatus`, `GetGripperCurPosition`, `GetGripperCurCurrent`, `GetGripperVoltage`, `GetGripperTemp`, `GetGripperCurSpeed`: reads realtime gripper data.
- `GetGripperRotNum/Speed/Torque`: reads rotating-gripper state.
- `SetSuckerCtrl`, `GetSuckerState`, `WaitSuckerState`: controls and monitors array suction cups.

### Force Sensor And Force Control

- `FT_GetConfig`, `FT_SetConfig`, `FT_Activate`, `FT_SetZero`, `FT_SetRCS`: configures and activates the force sensor.
- `FT_GetForceTorqueRCS`, `FT_GetForceTorqueOrigin`: reads processed and raw force/torque data.
- `FT_PdIden*`, `LoadIdentify*`, `ForceSensor*`: identifies payload and center of gravity.
- `FT_Guard`, `FT_Control`: force-based guard and constant-force control.
- `FT_SpiralSearch`, `FT_RotInsertion`, `FT_LinInsertion`, `FT_FindSurface`: force-guided search, insertion, and surface-finding tasks.
- `FT_ComplianceStart/Stop`, `ImpedanceControlStartStop`, `SetAdmittanceParams`: compliance, impedance, and admittance controls.
- `EndForceDragControl`, `ForceAndJointImpedanceStartStop`: force-drag and impedance-drag features.

### Conveyor, Tractor, External Axis

- `ConveyorStartEnd`, `ConveyorSetParam`, `ConveyorIODetect`, `ConveyorComDetect`, `ConveyorTrackStart/End`, `ConveyorTrackMoveL`: conveyor control and tracking.
- `TractorEnable`, `TractorHoming`, `TractorMoveL`, `TractorMoveC`, `TractorStop`: mobile tractor/device control.
- `AuxServo*`: 485 auxiliary servo configuration and control.
- `ExtDev*`: UDP external device/axis driver configuration.
- `ExtAxis*`: external-axis configuration, homing, jog, move, and synchronized J/L/C motion.
- `SetAuxDO/AO`, `GetAuxDI/AI`, `WaitAuxDI/AI`: extended IO.

### Welding, Weaving, Arc Tracking

- `ARCStart`, `ARCEnd`: starts/stops welding arc.
- `WeldingSetCurrent/Voltage`, `WeldingSetCurrentRelation/VoltageRelation`: sets current/voltage and analog mapping.
- `WeldingSetProcessParam`, `WeldingGetProcessParam`: manages welding process curves.
- `WeldingSet*GradualChangeStart/End`: gradual current/voltage changes.
- `WeaveSetPara`, `WeaveOnlineSetPara`, `WeaveStart/End`, `WeaveStartSim/EndSim`, `WeaveInspectStart/End`, `WeaveChangeStart/End`, `CustomWeaveSetPara/GetPara`: weaving/oscillation setup and execution.
- `SetForwardWireFeed`, `SetReverseWireFeed`, `SetAspirated`: wire feeding and gas control.
- `SegmentWeldStart/End`, `GetSegmentWeldPoint`: segmented welding.
- `WireSearchStart/End`, `GetWireSearchOffset`, `WireSearchWait`: wire-search/touch-sensing flow.
- `ArcWeldTraceControl`, `ArcWeldTraceAIChannel*`, `ArcWeldTrace*Para`, `ArcWeldTraceReplayStart/End`: arc-weld tracking.
- `WeldingSetCheckArcInterruptionParam`, `WeldingSetReWeldAfterBreakOffParam`, `WeldingStartReWeldAfterBreakOff`, `WeldingAbortWeldAfterBreakOff`: arc-interruption detection and recovery.

### Fieldbus, Open Lua, SmartTool

- `GetFieldBusConfig`, `FieldBusSlaveWriteDO/AO`, `FieldBusSlaveReadDI/AI`, `FieldBusSlaveWaitDI/AI`: fieldbus slave IO.
- `SetCtrlOpenLUAName`, `LoadCtrlOpenLUA`, `UnloadCtrlOpenLUA`: controller open-Lua protocol management.
- `SetAxleCommunicationParam`, `SetAxleLuaEnable`, `SetAxleLuaEnableDeviceType`, `SetAxleLuaGripperFunc`: end-effector Lua/device configuration.
- `AxleSensorConfig`, `AxleSensorActivate`, `AxleSensorRegWrite`: end-effector sensor configuration and register writing.
- `GetAxlePointRecordBtnState`, `GetSmarttoolBtnState`: reads end-effector/SmartTool button states.

### Laser, Seam Tracking, Focus

- `LaserSensorRecord*`, `LaserSensorReplay`, `LaserSensorRecordandReplay`, `MoveLTR`: laser-sensor recording and replay.
- `LaserTrackingLaserOn/Off`, `LaserTrackingTrackOn/Off`, `LaserTrackingLaserOnOff`, `LaserTrackingTrackOnOff`: laser and tracking on/off.
- `LaserTrackingSearchStart`, `LaserTrackingSearchStart_xyz`, `LaserTrackingSearchStart_point`, `LaserTrackingSearchStop`: fixed-direction or arbitrary-direction laser search.
- `LaserTrackingSensorConfig`, `LaserTrackingSensorSamplePeriod`, `LoadPosSensorDriver`, `UnLoadPosSensorDriver`: laser sensor/driver configuration.
- `LaserRecordPoint`, `MoveToLaserRecordStart/End`, `MoveToLaserSeamPos`, `GetLaserSeamPos`: record and move to seam/laser points.
- `SetFocusCalibPoint`, `ComputeFocusCalib`, `FocusStart`, `FocusEnd`, `SetFocusPosition`: focus calibration and focus following.

## Common Code Patterns

- Motion APIs usually call `GetSafetyCode()` before execution.
- Wrappers often cast parameters (`int`, `float`, `list(map(...))`) before XML-RPC calls.
- Many realtime query methods read directly from `self.robot_state_pkg` instead of calling XML-RPC.
- Some motion methods call `GetForwardKin` or `GetInverseKin` when joint or Cartesian poses are omitted.
- Many retry loops use `while flag: try ... except socket.error` without a dedicated timeout.

## Notes

- This file is a broad SDK wrapper, not the chess-robot business logic.
- Be careful with mutable default list arguments, unbounded retry loops, and a few methods that look copy/pasted and may call the wrong underlying API.
- For production usage, add explicit timeouts, validate list lengths, and log detailed failures.
# fairino/Robot.py - High Level Overview

File `fairino/Robot.py` la Python SDK wrapper de dieu khien robot Fairino qua XML-RPC, TCP socket realtime va cac kenh truyen file/socket phu. Phan lon ham trong class `RPC` chuan hoa tham so, kiem tra ket noi/an toan, roi goi API tuong ung tren robot controller.

## Kien truc chung

- XML-RPC toi cong `20003`: gui lenh dieu khien robot.
- TCP realtime toi cong `20004`: nhan goi trang thai robot lien tuc.
- Socket text command toi cong `8080`: mot so lenh stop/pause/resume/jog dac biet.
- File transfer qua cong `20010`/`20011`: upload/download Lua, point table, log, firmware, co header va MD5.
- Hau het API tra ve `error code`; `0` la thanh cong, khac `0` la loi.
- Decorator `@xmlrpc_timeout` chan lenh khi mat ket noi; `@log_call` log input/output cua ham.

## Cac struct va helper

- `ROBOT_AUX_STATE`: trang thai servo/axis phu qua 485.
- `EXT_AXIS_STATUS`: trang thai external axis UDP, gom pos/vel/error/limit/homing.
- `WELDING_BREAKOFF_STATE`: trang thai gian doan han va ho quang.
- `RobotStatePkg`: goi realtime lon chua robot/program state, error code, joint/TCP/flange pose, speed, torque, IO, analog, force sensor, emergency stop, gripper, external axis, payload, welding, upgrade state, coordinate hien tai, v.v.
- `BufferedFileHandler`, `LogWriterThread`: ho tro ghi log buffer/async.
- `calculate_file_md5`: tinh MD5 cho file upload/download.
- `RobotError`: tap hop ma loi SDK, socket, file, point table.

## Class `RPC`

`RPC` la class chinh cua SDK. Khi khoi tao, no tao XML-RPC proxy, mo socket realtime, chay thread nhan trang thai va kiem tra ket noi controller.

### Ket noi va realtime state

- `__init__`, `connect_to_robot`, `reconnect`, `CloseRPC`: khoi tao, ket noi, tu reconnect va dong ket noi.
- `robot_state_routine_thread*`: doc stream nhi phan realtime, tim header `0x5A5A`, kiem checksum, parse vao `RobotStatePkg`.
- `GetRobotRealTimeState`: tra ve snapshot `RobotStatePkg` hien tai.
- `GetSDKComState`, `GetSafetyCode`: kiem tra trang thai SDK va tin hieu safety stop.

### Logging

- `LoggerInit`, `setup_logging`, `SetLoggerLevel`: khoi tao log file va muc log.
- `log_debug/info/warning/error`, `log_call`: wrapper ghi log va decorator trace call.

### Robot co ban

- `GetSDKVersion`, `GetControllerIP`: thong tin SDK/controller.
- `Mode`: chuyen auto/manual.
- `DragTeachSwitch`, `IsInDragTeach`: bat/tat va kiem tra drag teach.
- `RobotEnable`: enable/disable robot.

### Motion chinh

- `StartJOG`, `StopJOG`, `ImmStopJOG`: jog theo joint/base/tool/wobj va dung jog.
- `MoveJ`: PTP/joint move; neu thieu Cartesian pose thi goi forward kinematics.
- `MoveL`: linear Cartesian move; neu thieu joint pose thi goi inverse kinematics.
- `MoveC`, `Circle`: circular/full-circle move.
- `NewSpiral`: spiral motion.
- `MoveCart`: Cartesian point-to-point.
- `StopMotion`, `StopMove`, `PauseMotion`, `ResumeMotion`: dung/tam dung/tiep tuc motion.
- `PointsOffsetEnable/Disable`: bat/tat offset toan bo diem.
- `AngularSpeedStart/End`, `AccSmoothStart/End`, `SingularAvoidStart/End`: dieu chinh toc do tu the, smooth gia toc, tranh ky di.
- `PtpFIRPlanningStart/End`, `LinArcFIRPlanningStart/End`: bat/tat FIR filter cho PTP/LIN/ARC.

### Servo va torque

- `ServoMoveStart/End`: bat/tat servo mode.
- `ServoJ`: servo theo joint target.
- `ServoCart`: servo theo Cartesian pose/increment.
- `ServoJTStart`, `ServoJT`, `ServoJTEnd`: dieu khien joint torque.

### Spline va trajectory

- `SplineStart/PTP/End`, `NewSplineStart/Point/End`: spline cu va spline moi.
- `SetTPDParam`, `SetTPDStart`, `SetWebTPDStop`, `SetTPDDelete`: ghi/xoa trajectory record.
- `LoadTPD`, `MoveTPD`, `GetTPDStartPose`: load/replay TPD.
- `LoadTrajectoryJ`, `MoveTrajectoryJ`, `TrajectoryJUpLoad/Delete`: trajectory J file.
- `LoadTrajectoryLA`, `MoveTrajectoryLA`: trajectory look-ahead.
- `SetTrajectoryJSpeed`, `SetTrajectoryJForceTorque/Fx/Fy/Fz/Tx/Ty/Tz`: thay doi speed/force/torque khi replay.

### IO

- `SetDO`, `SetToolDO`, `SetAO`, `SetToolAO`: ghi digital/analog output control box/tool.
- `GetDI`, `GetToolDI`, `GetAI`, `GetToolAI`, `GetDO`, `GetToolDO`: doc IO, nhieu ham doc truc tiep tu realtime state.
- `WaitDI`, `WaitMultiDI`, `WaitToolDI`, `WaitAI`, `WaitToolAI`: cho IO dat dieu kien.
- `SetOutputReset*`: cau hinh output co reset khi stop/pause hay khong.
- `MoveAOStart/Stop`, `MoveToolAOStart/Stop`: AO thay doi theo TCP speed.

### Coordinate, tool, work object, payload

- `SetToolPoint`, `ComputeTool`, `SetTcp4RefPoint`, `ComputeTcp4`: day va tinh TCP 6 diem/4 diem.
- `SetToolCoord/List`, `GetTCPOffset`, `GetToolCoordWithID`, `GetCurToolCoord`: quan ly tool coordinate.
- `SetExTCPPoint`, `ComputeExTCF`, `SetExToolCoord/List`: external tool coordinate.
- `SetWObjCoordPoint`, `ComputeWObjCoord`, `SetWObjCoord/List`: work object coordinate.
- `ComputeToolCoordWithPoints`, `ComputeWObjCoordWithPoints`: tinh coordinate tu tap diem truyen vao.
- `SetLoadWeight`, `SetLoadCoord`, `GetTargetPayload`, `GetTargetPayloadCog`: quan ly payload.
- `SetRobotInstallPos`, `SetRobotInstallAngle`, `GetRobotInstallAngle`: cau hinh cach lap robot.

### Safety, collision, limit

- `SetAnticollision`, `SetCollisionStrategy`: dat muc va chien luoc collision.
- `SetCollisionDetectionMethod`, `SetStaticCollisionOnOff`, `CustomCollisionDetectionStart/End`: chon method va threshold collision detection.
- `SetLimitPositive`, `SetLimitNegative`, `GetJointSoftLimitDeg`: soft limit joint.
- `ResetAllError`: xoa loi co the reset.
- `FrictionCompensationOnOff`, `SetFrictionValue_*`: bu ma sat.
- `SetPowerLimit`, `SetTorqueDetectionSwitch`: gioi han cong suat va kiem tra torque/tai.

### Query trang thai va kinematics

- `GetActualJointPosDegree/Radian`, `GetActualJointSpeedsDegree`, `GetActualJointAccDegree`: joint position/speed/acc.
- `GetActualTCPPose`, `GetActualToolFlangePose`, `GetTargetTCPSpeed`, `GetActualTCPSpeed`: TCP/flange pose va speed.
- `GetInverseKin`, `GetInverseKinRef`, `GetInverseKinHasSolution`, `GetForwardKin`: inverse/forward kinematics.
- `GetJointTorques`, `GetJointDriverTorque`, `GetJointDriverTemperature`: torque va nhiet driver.
- `GetRobotMotionDone`, `GetMotionQueueLength`, `GetRobotErrorCode`, `GetRobotEmergencyStopState`, `GetSafetyStopState`: motion/error/safety state.
- `GetProgramState`, `GetCurrentLine`, `GetLoadedProgram`, `GetRobotTeachingPoint`: trang thai chuong trinh va diem teach.

### Program, Lua, point table, file

- `LoadDefaultProgConfig`, `ProgramLoad/Run/Pause/Resume/Stop`: quan ly Lua/WebApp program tren robot.
- `PointTableDownLoad/UpLoad/Switch/UpdateLua`: quan ly point table DB.
- `LuaDownLoad`, `LuaUpload`, `LuaDelete`, `GetLuaList`: quan ly Lua file.
- `__FileDownLoad`, `__FileUpLoad`, `__FileDelete`: ham private dung chung cho file transfer.
- `OpenLuaUpload`, `AxleLuaUpload`: upload Lua giao thuc mo/controller/end-effector.
- `RbLogDownload`, `AllDataSourceDownload`, `DataPackageDownload`: tai log/data backup.

### Version, firmware, diagnostics

- `GetSoftwareVersion`, `GetSlaveHardVersion`, `GetHardwareversion`, `GetSlaveFirmVersion`, `GetFirmwareVersion`, `GetDHCompensation`: thong tin version va DH compensation.
- `SoftwareUpgrade`, `GetSoftwareUpgradeState`: upgrade software robot.
- `SetEncoderUpgrade`, `SetJointFirmwareUpgrade`, `SetCtrlFirmwareUpgrade`, `SetEndFirmwareUpgrade`, `JointAllParamUpgrade`, `KernelUpgrade`: upgrade encoder/firmware/kernel/config.
- `SlaveFileWrite`, `SetSysServoBootMode`: ghi file xuong EtherCAT slave, dua slave vao boot mode.
- `GetSlavePortErrCounter`, `SlavePortErrCounterClear`, `RobotMCULogCollect`: chan doan loi slave/MCU.

### Gripper va suction

- `GetGripperConfig`, `SetGripperConfig`: doc/cau hinh gripper.
- `ActGripper`, `MoveGripper`, `GetGripperMotionDone`: active, move va kiem tra gripper done.
- `GetGripperActivateStatus`, `GetGripperCurPosition`, `GetGripperCurCurrent`, `GetGripperVoltage`, `GetGripperTemp`, `GetGripperCurSpeed`: doc realtime gripper.
- `GetGripperRotNum/Speed/Torque`: doc gripper xoay.
- `SetSuckerCtrl`, `GetSuckerState`, `WaitSuckerState`: dieu khien va doc array suction cup.

### Force sensor va force control

- `FT_GetConfig`, `FT_SetConfig`, `FT_Activate`, `FT_SetZero`, `FT_SetRCS`: cau hinh force sensor.
- `FT_GetForceTorqueRCS`, `FT_GetForceTorqueOrigin`: doc force/torque processed va raw.
- `FT_PdIden*`, `LoadIdentify*`, `ForceSensor*`: nhan dang payload/COG va auto compute load.
- `FT_Guard`, `FT_Control`: guard va constant force control.
- `FT_SpiralSearch`, `FT_RotInsertion`, `FT_LinInsertion`, `FT_FindSurface`: search/insertion/surface finding bang force.
- `FT_ComplianceStart/Stop`, `ImpedanceControlStartStop`, `SetAdmittanceParams`: compliance/impedance/admittance.
- `EndForceDragControl`, `ForceAndJointImpedanceStartStop`: force drag va impedance drag.

### Conveyor, tractor, external axis

- `ConveyorStartEnd`, `ConveyorSetParam`, `ConveyorIODetect`, `ConveyorComDetect`, `ConveyorTrackStart/End`, `ConveyorTrackMoveL`: dieu khien va tracking conveyor.
- `TractorEnable`, `TractorHoming`, `TractorMoveL`, `TractorMoveC`, `TractorStop`: dieu khien mobile tractor.
- `AuxServo*`: cau hinh/dieu khien servo 485.
- `ExtDev*`: cau hinh driver UDP external device/axis.
- `ExtAxis*`: cau hinh, homing, jog, move, sync move J/L/C voi robot.
- `SetAuxDO/AO`, `GetAuxDI/AI`, `WaitAuxDI/AI`: IO mo rong.

### Welding, weaving, arc tracking

- `ARCStart`, `ARCEnd`: bat/tat ho quang han.
- `WeldingSetCurrent/Voltage`, `WeldingSetCurrentRelation/VoltageRelation`: set dong/ap va mapping analog.
- `WeldingSetProcessParam`, `WeldingGetProcessParam`: cau hinh welding process curve.
- `WeldingSet*GradualChangeStart/End`: gradual change dong/ap.
- `WeaveSetPara`, `WeaveOnlineSetPara`, `WeaveStart/End`, `WeaveStartSim/EndSim`, `WeaveInspectStart/End`, `WeaveChangeStart/End`, `CustomWeaveSetPara/GetPara`: weaving/oscillation.
- `SetForwardWireFeed`, `SetReverseWireFeed`, `SetAspirated`: cap day va khi.
- `SegmentWeldStart/End`, `GetSegmentWeldPoint`: han phan doan.
- `WireSearchStart/End`, `GetWireSearchOffset`, `WireSearchWait`: wire search/touch sensing.
- `ArcWeldTraceControl`, `ArcWeldTraceAIChannel*`, `ArcWeldTrace*Para`, `ArcWeldTraceReplayStart/End`: arc weld tracking.
- `WeldingSetCheckArcInterruptionParam`, `WeldingSetReWeldAfterBreakOffParam`, `WeldingStartReWeldAfterBreakOff`, `WeldingAbortWeldAfterBreakOff`: detect va recover khi ngat ho quang.

### Fieldbus, open Lua, SmartTool

- `GetFieldBusConfig`, `FieldBusSlaveWriteDO/AO`, `FieldBusSlaveReadDI/AI`, `FieldBusSlaveWaitDI/AI`: fieldbus slave IO.
- `SetCtrlOpenLUAName`, `LoadCtrlOpenLUA`, `UnloadCtrlOpenLUA`: quan ly LUA protocol mo o controller.
- `SetAxleCommunicationParam`, `SetAxleLuaEnable`, `SetAxleLuaEnableDeviceType`, `SetAxleLuaGripperFunc`: cau hinh end-effector Lua va device.
- `AxleSensorConfig`, `AxleSensorActivate`, `AxleSensorRegWrite`: cau hinh sensor dau truc.
- `GetAxlePointRecordBtnState`, `GetSmarttoolBtnState`: doc nut dau truc/SmartTool.

### Laser, seam tracking, focus

- `LaserSensorRecord*`, `LaserSensorReplay`, `LaserSensorRecordandReplay`, `MoveLTR`: record/replay bang laser sensor.
- `LaserTrackingLaserOn/Off`, `LaserTrackingTrackOn/Off`, `LaserTrackingLaserOnOff`, `LaserTrackingTrackOnOff`: bat/tat laser va tracking.
- `LaserTrackingSearchStart`, `LaserTrackingSearchStart_xyz`, `LaserTrackingSearchStart_point`, `LaserTrackingSearchStop`: laser search theo huong co dinh/tuy y.
- `LaserTrackingSensorConfig`, `LaserTrackingSensorSamplePeriod`, `LoadPosSensorDriver`, `UnLoadPosSensorDriver`: cau hinh laser sensor/driver.
- `LaserRecordPoint`, `MoveToLaserRecordStart/End`, `MoveToLaserSeamPos`, `GetLaserSeamPos`: ghi va di chuyen toi seam/laser point.
- `SetFocusCalibPoint`, `ComputeFocusCalib`, `FocusStart`, `FocusEnd`, `SetFocusPosition`: focus calibration/following.

## Pattern chung khi doc code

- Motion API thuong goi `GetSafetyCode()` truoc khi chay.
- Wrapper thuong ep kieu tham so (`int`, `float`, `list(map(...))`) truoc khi goi XML-RPC.
- Nhieu ham query realtime doc truc tiep tu `self.robot_state_pkg` thay vi goi XML-RPC.
- Neu thieu joint/cartesian pose, mot so ham tu goi `GetForwardKin` hoac `GetInverseKin`.
- Nhieu vong retry `while flag: try ... except socket.error` khong co timeout rieng.

## Luu y

- File nay la SDK wrapper rat rong, khong phai business logic cua chess robot.
- Co mot so diem can canh giac: mutable default list, retry vo han, va vai ham co kha nang copy/paste nham API.
- Neu dung production, nen bo sung timeout, validate do dai list, va logging loi chi tiet hon.
"""Independent manual test for moving one chess piece with a Fairino robot.

This file does not import or depend on robot_middleware.py.

Dry run:
    python test_move_piece.py

Real robot move:
    python test_move_piece.py --piece white_pawn --from e2 --to e4 --yes

Simulator smoke test with a small TCP movement:
    python test_move_piece.py --sim-smoke --yes

Simulator chess test using middleware-style board deltas:
    python test_move_piece.py --sim-chess --piece white_pawn --from e2 --to e4 --yes

Read current TCP pose as home:
    python test_move_piece.py --get-home
"""

import argparse
from fairino import Robot


ROBOT_IP_ADDRESS = "100.99.88.2"
CELL_SIZE = 40
CELL_CENTER_OFFSET = 20
SAFE_Z = 217.976
# Initial TCP pose from the robot teach pendant / web UI.
HOME_POSE = [-162.524, -72.947, 432.375, 178.429, 0.744, 173.252]
MIDDLEWARE_HOME_POSE = [145.527, 329.086, 217.976, 178.467, 1.849, -136.785]
TCP_ORIENTATION = [HOME_POSE[3], HOME_POSE[4], HOME_POSE[5]]
SIM_TEST_OFFSET_X = 20.0

PIECE_Z = {
    "pawn": 22,
    "rook": 27,
    "king": 42,
    "bishop": 30,
    "knight": 25,
    "queen": 43,
}

# Gripper commands are intentionally disabled for this movement-only test.
# GRIPPER_ID = 1
# GRIPPER_OPEN = 0
# GRIPPER_CLOSE = 80
# GRIPPER_SPEED = 50
# GRIPPER_FORCE = 50
# GRIPPER_MAX_TIME = 30000
# GRIPPER_BLOCK = 1

TOOL_ID = 1
USER_ID = 1
FAST_VEL = 100.0
SLOW_VEL = 50.0
BLEND_R = 0.0


def piece_type(piece_name):
    if "_" in piece_name:
        return piece_name.split("_", 1)[1]
    return piece_name


def chess_square_to_robot_pose(piece_name, square):
    if len(square) != 2:
        raise ValueError("Square must look like e2, a1, h8")

    file_char = square[0].lower()
    rank_char = square[1]

    if file_char < "a" or file_char > "h":
        raise ValueError("File must be a-h")

    rank_index = int(rank_char) - 1
    if rank_index < 0 or rank_index > 7:
        raise ValueError("Rank must be 1-8")

    file_index = ord(file_char) - ord("a")
    x = file_index * CELL_SIZE + CELL_CENTER_OFFSET
    y = rank_index * CELL_SIZE + CELL_CENTER_OFFSET
    z = PIECE_Z.get(piece_type(piece_name).lower(), 25)
    return [x, y, z, *TCP_ORIENTATION]


def get_current_home_pose(robot_ip):
    """Read current TCP pose from robot/simulator."""
    robot = Robot.RPC(robot_ip)
    try:
        error, pose = robot.GetActualTCPPose()
        if error != 0:
            raise RuntimeError(f"GetActualTCPPose failed with error code {error}")
        return [float(value) for value in pose]
    finally:
        robot.CloseRPC()


def chess_square_to_sim_pose(piece_name, square, origin_square, home_pose):
    """Keep middleware board deltas, but anchor origin_square at HOME_POSE."""
    origin_pose = chess_square_to_robot_pose(piece_name, origin_square)
    square_pose = chess_square_to_robot_pose(piece_name, square)
    orientation = [home_pose[3], home_pose[4], home_pose[5]]
    return [
        home_pose[0] + (square_pose[0] - origin_pose[0]),
        home_pose[1] + (square_pose[1] - origin_pose[1]),
        home_pose[2],
        *orientation,
    ]


def middleware_chess_square_to_pose(piece_name, square):
    """Use the same absolute board coordinate formula as robotic_middleware."""
    pose = chess_square_to_robot_pose(piece_name, square)
    return [pose[0], pose[1], MIDDLEWARE_HOME_POSE[2], MIDDLEWARE_HOME_POSE[3], MIDDLEWARE_HOME_POSE[4], MIDDLEWARE_HOME_POSE[5]]


def move_l(robot, pose, vel=FAST_VEL, blend_r=BLEND_R, blend_mode=None):
    kwargs = {
        "desc_pos": pose,
        "tool": TOOL_ID,
        "user": USER_ID,
        "vel": vel,
        "blendR": blend_r,
    }
    if blend_mode is not None:
        kwargs["blendMode"] = blend_mode

    error = robot.MoveL(**kwargs)
    if error != 0:
        raise RuntimeError(f"MoveL failed with error code {error}: {pose}")


# def move_gripper(robot, position):
#     error = robot.MoveGripper(
#         GRIPPER_ID,
#         position,
#         GRIPPER_SPEED,
#         GRIPPER_FORCE,
#         GRIPPER_MAX_TIME,
#         GRIPPER_BLOCK,
#         0,
#         0,
#         0,
#         0,
#     )
#     if error != 0:
#         raise RuntimeError(f"MoveGripper failed with error code {error}")


def move_piece(piece_name, from_square, to_square, robot_ip):
    from_pose = chess_square_to_robot_pose(piece_name, from_square)
    to_pose = chess_square_to_robot_pose(piece_name, to_square)

    above_from = [from_pose[0], from_pose[1], SAFE_Z, *TCP_ORIENTATION]
    pick_pose = from_pose
    above_to = [to_pose[0], to_pose[1], SAFE_Z, *TCP_ORIENTATION]
    place_pose = [to_pose[0], to_pose[1], from_pose[2], *TCP_ORIENTATION]

    robot = Robot.RPC(robot_ip)
    try:
        robot.SetSpeed(20)
        print("Connected. Starting simple move sequence...")

        move_l(robot, HOME_POSE)
        # move_gripper(robot, GRIPPER_OPEN)

        move_l(robot, above_from)
        move_l(robot, pick_pose, vel=SLOW_VEL, blend_r=-1, blend_mode=1)
        # move_gripper(robot, GRIPPER_CLOSE)

        move_l(robot, above_from)
        move_l(robot, above_to)
        move_l(robot, place_pose, vel=SLOW_VEL, blend_r=-1, blend_mode=1)
        # move_gripper(robot, GRIPPER_OPEN)

        move_l(robot, above_to)
        move_l(robot, HOME_POSE)
        print("Move sequence completed.")
    finally:
        robot.CloseRPC()


def sim_smoke_move(robot_ip):
    """Move a tiny distance from the current initial pose for simulator validation."""
    target_pose = [
        HOME_POSE[0] + SIM_TEST_OFFSET_X,
        HOME_POSE[1],
        HOME_POSE[2],
        HOME_POSE[3],
        HOME_POSE[4],
        HOME_POSE[5],
    ]

    robot = Robot.RPC(robot_ip)
    try:
        robot.SetSpeed(20)
        print("Connected. Starting simulator smoke move...")
        print(f"Initial pose: {HOME_POSE}")
        print(f"Target pose:  {target_pose}")
        move_l(robot, HOME_POSE, vel=20.0, blend_r=-1)
        move_l(robot, target_pose, vel=20.0, blend_r=-1)
        move_l(robot, HOME_POSE, vel=20.0, blend_r=-1)
        print("Simulator smoke move completed.")
    finally:
        robot.CloseRPC()


def sim_chess_move(piece_name, from_square, to_square, robot_ip, home_pose):
    """Test a chess move in sim while preserving middleware board spacing."""
    from_pose = chess_square_to_sim_pose(piece_name, from_square, from_square, home_pose)
    to_pose = chess_square_to_sim_pose(piece_name, to_square, from_square, home_pose)

    robot = Robot.RPC(robot_ip)
    try:
        robot.SetSpeed(20)
        print("Connected. Starting simulator chess move...")
        print(f"Sim {from_square} pose: {from_pose}")
        print(f"Sim {to_square} pose:   {to_pose}")
        move_l(robot, from_pose, vel=20.0, blend_r=-1)
        move_l(robot, to_pose, vel=20.0, blend_r=-1)
        move_l(robot, from_pose, vel=20.0, blend_r=-1)
        print("Simulator chess move completed.")
    finally:
        robot.CloseRPC()


def middleware_chess_move(piece_name, from_square, to_square, robot_ip):
    """Test using absolute coordinates copied from robotic_middleware."""
    from_pose = middleware_chess_square_to_pose(piece_name, from_square)
    to_pose = middleware_chess_square_to_pose(piece_name, to_square)

    robot = Robot.RPC(robot_ip)
    try:
        robot.SetSpeed(20)
        print("Connected. Starting middleware-coordinate chess move...")
        print(f"Middleware home pose: {MIDDLEWARE_HOME_POSE}")
        print(f"Middleware {from_square} pose: {from_pose}")
        print(f"Middleware {to_square} pose:   {to_pose}")
        move_l(robot, MIDDLEWARE_HOME_POSE, vel=20.0, blend_r=-1)
        move_l(robot, from_pose, vel=20.0, blend_r=-1)
        move_l(robot, to_pose, vel=20.0, blend_r=-1)
        move_l(robot, MIDDLEWARE_HOME_POSE, vel=20.0, blend_r=-1)
        print("Middleware-coordinate chess move completed.")
    finally:
        robot.CloseRPC()


def parse_args():
    parser = argparse.ArgumentParser(description="Move one chess piece using Fairino RPC.")
    parser.add_argument("--piece", default="white_pawn", help="Example: white_pawn, black_knight")
    parser.add_argument("--from", dest="from_square", default="e2", help="Example: e2")
    parser.add_argument("--to", dest="to_square", default="e4", help="Example: e4")
    parser.add_argument("--robot-ip", default=ROBOT_IP_ADDRESS)
    parser.add_argument("--get-home", action="store_true", help="Print current TCP pose from robot/simulator")
    parser.add_argument("--sim-smoke", action="store_true", help="Run a small move from HOME_POSE for simulator testing")
    parser.add_argument("--sim-chess", action="store_true", help="Run chess move in sim using middleware board deltas")
    parser.add_argument("--middleware-coords", action="store_true", help="Run chess move using absolute robotic_middleware coordinates")
    parser.add_argument("--auto-home", action="store_true", help="Use current TCP pose as sim-chess home")
    parser.add_argument("--yes", action="store_true", help="Actually move the robot")
    return parser.parse_args()


def main():
    args = parse_args()
    print(f"Piece: {args.piece}")
    print(f"Move:  {args.from_square} -> {args.to_square}")
    print(f"Robot: {args.robot_ip}")

    if args.get_home:
        pose = get_current_home_pose(args.robot_ip)
        print(f"Current TCP pose: {pose}")
        print(f"HOME_POSE = {pose}")
        return

    if args.sim_smoke:
        target_pose = [HOME_POSE[0] + SIM_TEST_OFFSET_X, HOME_POSE[1], HOME_POSE[2], *TCP_ORIENTATION]
        if not args.yes:
            print("Dry run only. Add --yes to run simulator smoke move.")
            print(f"Initial pose: {HOME_POSE}")
            print(f"Target pose:  {target_pose}")
            return

        sim_smoke_move(args.robot_ip)
        return

    if args.sim_chess:
        home_pose = get_current_home_pose(args.robot_ip) if args.auto_home else HOME_POSE
        from_pose = chess_square_to_sim_pose(args.piece, args.from_square, args.from_square, home_pose)
        to_pose = chess_square_to_sim_pose(args.piece, args.to_square, args.from_square, home_pose)
        if not args.yes:
            print("Dry run only. Add --yes to run simulator chess move.")
            print(f"Home pose: {home_pose}")
            print(f"Middleware-relative {args.from_square} pose: {from_pose}")
            print(f"Middleware-relative {args.to_square} pose:   {to_pose}")
            return

        sim_chess_move(args.piece, args.from_square, args.to_square, args.robot_ip, home_pose)
        return

    if args.middleware_coords:
        from_pose = middleware_chess_square_to_pose(args.piece, args.from_square)
        to_pose = middleware_chess_square_to_pose(args.piece, args.to_square)
        if not args.yes:
            print("Dry run only. Add --yes to run with middleware coordinates.")
            print(f"Middleware home pose: {MIDDLEWARE_HOME_POSE}")
            print(f"Middleware {args.from_square} pose: {from_pose}")
            print(f"Middleware {args.to_square} pose:   {to_pose}")
            return

        middleware_chess_move(args.piece, args.from_square, args.to_square, args.robot_ip)
        return

    if not args.yes:
        from_pose = chess_square_to_robot_pose(args.piece, args.from_square)
        to_pose = chess_square_to_robot_pose(args.piece, args.to_square)
        print("Dry run only. Add --yes after checking robot safety.")
        print(f"Pick pose:  {from_pose}")
        print(f"Place pose: {[to_pose[0], to_pose[1], from_pose[2], *TCP_ORIENTATION]}")
        return

    move_piece(args.piece, args.from_square, args.to_square, args.robot_ip)


if __name__ == "__main__":
    main()
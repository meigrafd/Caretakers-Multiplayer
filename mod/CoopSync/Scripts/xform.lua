-- Transform maths in Lua (P25): the own sender works out its place on the
-- deck 30 times a second, and each KismetMathLibrary call (InverseTransform-
-- Location, MakeTransform, TransformLocation) is a UFunction call of its own.
-- The boat's transform is read once and the rest is done here, with Unreal's
-- own formulas (FQuat::RotateVector, FTransform::InverseTransformPosition,
-- FQuat::Rotator's yaw). Pure Lua: tested offline (luatests/test_xform.py).
local M = {}

-- The fields of an FTransform as plain numbers, into out (a table the caller
-- keeps). nil when the struct does not have them (another UE4SS): the caller
-- then goes the old way through KismetMathLibrary.
function M.read(tf, out)
    local q, t, s = tf.Rotation, tf.Translation, tf.Scale3D
    if not (q and t and s) then return nil end
    local qw = q.W
    if type(qw) ~= "number" then return nil end
    out.qx, out.qy, out.qz, out.qw = q.X, q.Y, q.Z, qw
    out.tx, out.ty, out.tz = t.X, t.Y, t.Z
    out.sx, out.sy, out.sz = s.X, s.Y, s.Z
    return out
end

-- v rotated by the unit quaternion (qx, qy, qz, qw): FQuat::RotateVector,
-- v' = v + w * T + Q x T with T = 2 (Q x v).
function M.rotate(qx, qy, qz, qw, x, y, z)
    local tx, ty, tz = 2 * (qy * z - qz * y), 2 * (qz * x - qx * z), 2 * (qx * y - qy * x)
    return x + qw * tx + (qy * tz - qz * ty),
        y + qw * ty + (qz * tx - qx * tz),
        z + qw * tz + (qx * ty - qy * tx)
end

-- Unreal's SafeScaleReciprocal: a zero scale gives 0, not infinity.
local function recip(s)
    if math.abs(s) <= 1e-8 then return 0 end
    return 1 / s
end

-- A world location in the transform's frame (InverseTransformLocation).
function M.inverseLocation(t, x, y, z)
    local rx, ry, rz = M.rotate(-t.qx, -t.qy, -t.qz, t.qw, x - t.tx, y - t.ty, z - t.tz)
    return rx * recip(t.sx), ry * recip(t.sy), rz * recip(t.sz)
end

-- A location in the transform's frame in the world (TransformLocation).
function M.location(t, x, y, z)
    local rx, ry, rz = M.rotate(t.qx, t.qy, t.qz, t.qw, x * t.sx, y * t.sy, z * t.sz)
    return rx + t.tx, ry + t.ty, rz + t.tz
end

-- The same without the scale (a frame made with scale 1, as MakeTransform
-- with Scale3D 1 was).
function M.locationNoScale(t, x, y, z)
    local rx, ry, rz = M.rotate(t.qx, t.qy, t.qz, t.qw, x, y, z)
    return rx + t.tx, ry + t.ty, rz + t.tz
end

-- The rotation's yaw in degrees, as FQuat::Rotator gives it.
function M.yaw(t)
    local yy = 2 * (t.qw * t.qz + t.qx * t.qy)
    local yx = 1 - 2 * (t.qy * t.qy + t.qz * t.qz)
    return math.deg(math.atan(yy, yx))
end

return M

"""Optional Cartesian move with an explicit interval of acceptable pad tilts."""
import math
from kinematics import solve_ik
from skillbook import Skillbook


def allowed_tilts(interval, preferred):
    if not isinstance(interval,(list,tuple)) or len(interval)!=2:
        raise ValueError("tilt_range_deg requires [minimum, maximum] in degrees")
    lo,hi=interval
    if not all(type(v) in (int,float) and math.isfinite(v) for v in (lo,hi,preferred)):
        raise ValueError("Tilt bounds and preferred tilt must be finite numbers")
    if not -180 <= lo <= preferred <= hi <= 180:
        raise ValueError("The explicit interval must contain the preferred tilt and lie within [-180,180]")
    grid=range(5*math.ceil(lo/5),5*math.floor(hi/5)+1,5)
    return sorted({preferred,lo,hi,*grid},key=lambda a:(abs(a-preferred),a))


class BoundedTiltSkillbook(Skillbook):
    def greeting(self):
        info=super().greeting()
        info["commands"]["move"]["tilt_range_deg"]="Optional [minimum, maximum] acceptable pad tilt, degrees. Includes tilt_deg (default 0). The local IK tries the preferred tilt, then permitted grid angles and endpoints at the same XYZ and roll before moving. Use an exact tilt if orientation matters."
        return info

    def step(self,req):
        if not isinstance(req,dict) or "tilt_range_deg" not in req:
            return super().step(req)
        if req.get("skill")!="move" or "xyz_m" not in req:
            raise ValueError("tilt_range_deg requires a Cartesian move")
        preferred=req.get("tilt_deg",0.)
        roll=req.get("roll_deg",-87.2)
        candidates=allowed_tilts(req["tilt_range_deg"],preferred)
        for angle in candidates:
            try:
                solve_ik(self.bench.model,self.bench.data,req["xyz_m"],angle,roll)
            except ValueError as e:
                if not str(e).startswith("IK target outside tolerance:"):raise
                continue
            cmd={k:v for k,v in req.items() if k!="tilt_range_deg"}
            cmd["tilt_deg"]=angle
            result=super().step(cmd)
            result["applied_tilt_deg"]=angle
            return result
        raise ValueError("No tested IK pose lies inside the permitted tilt range at this XYZ and roll. Arm stationary.")

"""Per-recording asymmetric curve and envelope fitting for fixed Auto drive."""
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from scipy.optimize import least_squares

from .auto_drive import CASCADE, circuit
from .feedback3 import RATE, host_kernel

# Warm start: fitted to StingingSun sweeps, noise and decay recordings at 96 kHz.
# The 39 circuit values use the same units as auto_drive.SEED. Knots are
# residuals around the saturator, alternating positive and negative sides
# for input, output, fast, sustain and feedback respectively. Zero is pinned.
BASE = np.array([
    5.09955328, 3.570974151, -0.4850936023, 0.5993080183, 9.366311296, 5.732171534,
    1.602055127, 3.553851428, 4.129880442, -1.46554118, 8.928223535, -0.8460438645,
    3.872233714, 1.446056266, -0.01196233668, -0.009309708362, -0.0003163856972, -0.1255149727,
    -7.858584499, 6.969119407, -1.101407371, -0.2135663832, 0.6104494187, -0.05559767842,
    -149.8281024, -10.09068944, 2.948531454, -0.7402221217, -5.528241322, 0.5836920371,
    -5.477230782, 0.8164890229, -0.1212774051, -18.39689765, -11.54844547, 0.4548032421,
    -0.4708195827, -0.9579181915, 1.435001337,
])
KNOTS = np.array([
    0.0007084680641, -0.0003749947715, 0.005705419803, 0.003439632511, 0.01676819467, -0.02996259543, -0.02760702958, 0.1157675198,
    -0.0004824358314, -0.001477800433, -0.001051161452, -0.002315282782, -0.008238626271, -0.0002428410648, 0.07869772088, 0.0802042698,
    0.02082955517, 0.03317013513, 0.04840115531, 0.03877148071, 0.01355402961, 0.02643796351, 0.02134614424, -0.01408660782,
    -0.02412377916, -0.03849351723, -0.05290785863, -0.05368569087, -0.0367900016, -0.03486495246, -0.0338937032, -0.0296699033,
    0.01390825528, -0.008004138432, -0.01584559746, 0.00772120127, 0.02906985392, 0.006568658615, 0.01487316591, 0.05099954494,
    0.00303055461, 0.02624110895, 0.04962381948, 0.05391937349, 0.02892094898, 0.01230235253, -0.005832225952, -0.0006343926177,
    -0.04717923484, -0.04425660519, -0.03955427438, -0.03629504423, -0.03429588253, -0.02998761597, -0.02854470582, -0.0284338498,
    0.03142653623, 0.01892712327, -0.01851960662, -0.03453121728, -0.03810779211, -0.03686342531, -0.02470051503, -0.03375713142,
    -0.02758114739, -0.04537340264, -0.1228556276, -0.1225196439, 0.1281443327, 0.04106383668, 0.01012649813, 0.2484760153,
    0.0354866277, 0.05742924021, 0.1316883364, 0.1393645577, -0.08438539575, -0.06091798176, -0.005321885349, -0.1062540854,
])
MOTION = np.array([
    0.1295079036, 0.2809566056, -0.003125303985, -0.05346444149, 0.04742417997,
    -0.0006025450361, 0.03069365986, 0.7529050549, 0.000113283143, 1.265393337,
    0.3842757915, -0.1111568021, 0.02668366956, -0.4705517583, 0.6197387635,
    1.998603034, 0.0001605974478, 0.3914244535, 0.06238868057,
])


def initial():
    return np.zeros(94)


def learned_model(delta):
    model = circuit(delta[:7], BASE)
    motion = MOTION.copy()
    motion[:7] += delta[7:14]
    knots = (KNOTS + delta[14:]).reshape(10,8)
    model.update(motion=motion.astype('f'), curves=np.pad(knots,((0,0),(1,0))).astype('f'))
    return model


def safe_response(run):
    # Exercise quiet and overloaded inputs, then check for self-oscillation.
    noise = np.random.default_rng(42).uniform(-1,1,RATE//2)
    probe = np.concatenate((np.zeros(512),.01*noise,noise,4*noise,np.zeros(2*RATE)))
    y = run(probe)
    return not y[:512].any() and np.max(np.abs(y))<4 and np.max(np.abs(y[-RATE//4:]))<1e-4


def fit_curves(rows,pair,start,errors,check,stage):
    """Only train on the supplied fit rows. errors() uses separate tuning WAVs."""
    zero = initial()
    limits = np.r_[[.6,.6,.6,.6,1.,2.,.7], [.15,.15,.06,.06,.03,.05,.05],
                   np.full(16,.03),np.full(48,.10),np.full(16,.035)]
    data = []
    for t in rows:
        x,y = pair(t)
        n = len(y) if t['excitation']=='log' else min(len(y),RATE//3)
        target = y[:n:23]
        norm = np.linalg.norm(target)
        if norm>1e-7:
            data.append((x[:start+n],target,norm))
    if not data:
        return None
    with host_kernel(CASCADE,learned_model(zero)) as (install,run), ThreadPoolExecutor(max_workers=8) as pool:
        def loss_for_take(row):
            x,y,norm = row
            return (run(x)[start::23]-y)/norm

        def residual(d):
            check()
            install(learned_model(d))
            # C render state is local to each take. Drain every worker before
            # installing the next set of shared read-only coefficients.
            loss = list(pool.map(loss_for_take,data))
            # Shrink unsupported knots and discourage abrupt changes in slope.
            smooth = np.diff(d[14:].reshape(10,8),axis=1)
            return np.concatenate([*loss,.014*d/limits,.13*smooth.ravel()])

        iteration = 0
        def jac(d):
            nonlocal iteration
            iteration += 1
            stage(2,f'Learning clipping curves and envelopes · pass {iteration} of up to 9')
            base = residual(d)
            steps = np.minimum(.002,.02*limits)
            return np.column_stack([(residual(d+s)-base)/h for s,h in zip(np.diag(steps),steps)])

        install(learned_model(zero))
        best, scores = zero, errors(run,0)
        stage(2,'Learning asymmetric clipping and envelope response…')
        fit = least_squares(residual,zero,jac=jac,bounds=(-limits,limits),max_nfev=9)
        install(learned_model(fit.x))
        candidate = errors(run,0)
        if np.mean(candidate)<np.mean(scores) and safe_response(run):
            best, scores = fit.x, candidate
        model = learned_model(best)
        install(model)
        if not safe_response(run):
            return None
        return model,scores,best.tolist()

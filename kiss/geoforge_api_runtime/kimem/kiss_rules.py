"""KISS structural-analysis classifiers, copied WORD FOR WORD by tools/gen_kiss_rules.py.

Source: <server-root> (sha256 35c913d67efe9c9bc87f40415d430607080730feff91e1f9a0ff94a27645297a)
Do not edit by hand; regenerate. Only names were changed where two scripts reuse one name
(analysis_1c CATEGORIES -> TOOL_FUNCTION_PATTERNS)."""

import re

# ---- from analysis_1c_tool_functions.py (sha256 538b8c19f222d99f)
TOOL_FUNCTION_PATTERNS = {
    "forcing_prep": [
        r"forc", r"meteorolog", r"download", r"reformat", r"regrid", r"input.?data",
        r"climate", r"precip", r"temperature", r"weather", r"driving.?data",
        r"boundary.?cond", r"prepare.*input", r"convert.*forc", r"era5", r"nldas",
    ],
    "unit_conversion": [
        r"unit", r"convert.*(?:kg|mm|celsius|kelvin|watt)", r"transform.?unit",
        r"unit.?conv", r"unit.?trap",
    ],
    "parameter_estimation": [
        r"param(?:eter)?", r"estimat", r"soil.?map", r"land.?cover", r"lookup",
        r"calibrat", r"soil.*prop", r"vegetation", r"hwsd", r"land.?use",
        r"sensitivity", r"initial.?val",
    ],
    "spatial_processing": [
        r"grid", r"shapefile", r"basin", r"delineat", r"coordinate", r"spatial",
        r"raster", r"polygon", r"catchment", r"watershed", r"hru", r"subcatch",
        r"dem\b", r"geograph", r"mesh", r"domain.*setup", r"bathymetr",
    ],
    "config_generation": [
        r"config", r"namelist", r"control", r"write.?config", r"generate.?config",
        r"template", r"settings", r"\.cfg", r"\.nml", r"\.ini", r"setup.*run",
        r"time.*sim", r"file.*cio", r"print.*prt", r"adapt.*project",
    ],
    "output_processing": [
        r"output", r"read.?output", r"plot", r"visuali[zs]", r"format.?output",
        r"extract", r"timeseries", r"hydrograph", r"parse.*out", r"mass.?balance",
        r"discharge", r"nutrient.*output",
    ],
    "validation": [
        r"\bNSE\b", r"\bKGE\b", r"\bRMSE\b", r"metric", r"validat", r"observed",
        r"evaluat", r"performance", r"compare", r"benchmark", r"score",
        r"compute.*metric", r"water.?quality",
    ],
}


# ---- from analysis_3_triplet_failures.py (sha256 a86b9a7b74e99f3c)
CATEGORY_RULES = [
    ("UNIT", [
        re.compile(r"unit[\s_]*(conv|mismatch|trap|error)", re.I),
        # Specific unit mentions in context of conversion/mismatch
        re.compile(r"(mm.day|m.day|mm.hr|kg.m.{0,3}s|W.m.{0,3}2|MJ.m|kJ.m|inches.day|cm.day|m.s\b).{0,30}(convert|instead|expect|wrong|not)", re.I),
        re.compile(r"(convert|instead|expect|wrong|not).{0,30}(mm.day|m.day|mm.hr|kg.m.{0,3}s|W.m.{0,3}2|MJ.m|kJ.m)", re.I),
        # Explicit conversion factors
        re.compile(r"\b(conversion factor|multiply by|divide by|÷|×)\b.{0,30}\b(unit|precip|temp|press|wind|radi)", re.I),
        # Explicit magnitude errors with numeric factors
        re.compile(r"(1000x|100x|24x|86400|3600|10800|273\.15).{0,20}(too|error|wrong|factor|off)", re.I),
        re.compile(r"(off by|factor of).{0,10}(10|100|1000|24|86400|3600)", re.I),
        # Explicit "wrong unit" phrases
        re.compile(r"(wrong unit|unit.{0,10}wrong|unit.{0,10}mismatch|magnitude.{0,10}off)", re.I),
        # Specific physical quantity + unit context
        re.compile(r"(precipitation|rainfall).{0,30}(kg.m|mm.day|m.day|mm.hr|mm.s).{0,20}(convert|expect|instead|not)", re.I),
        re.compile(r"(vapor pressure|specific humidity|relative humidity).{0,20}(fraction|percent|0-1|0-100)", re.I),
        re.compile(r"(radiation|solar|shortwave|longwave).{0,20}(MJ|kJ|W/m).{0,15}(convert|instead|expect)", re.I),
        re.compile(r"(celsius|kelvin|fahrenheit).{0,20}(convert|instead|not|wrong)", re.I),
        re.compile(r"unit_conversion", re.I),
        # Temperature with 273 offset
        re.compile(r"(temperature|temp).{0,30}(273|kelvin|celsius).{0,15}(convert|subtract|add|offset)", re.I),
        # Pressure unit mismatch
        re.compile(r"(pressure|Pa|hPa|mbar).{0,20}(100x|convert|expect|wrong unit)", re.I),
        # --- NEW: Explicit magnitude factors in diagnosis (86400x, 1e12, etc.) ---
        re.compile(r"\b(86400x|3283x|57\.3x|57x|1e12|1e5)\b", re.I),
        re.compile(r"(Darcy|D\b).{0,20}instead of.{0,10}m\^?2", re.I),
        re.compile(r"(atm|bar)\b.{0,15}instead of.{0,10}Pa\b", re.I),
        re.compile(r"1/(cm|Pa).{0,20}(convention|instead|factor)", re.I),
        re.compile(r"(cm\^?2/s|m\^?2/s).{0,20}instead of", re.I),
        re.compile(r"(RADIANS|radians).{0,15}instead of.{0,10}(DEGREES|degrees)", re.I),
        re.compile(r"(STERADIANS|steradians|degrees²|radians²)", re.I),
        re.compile(r"(PSU|practical salinity).{0,20}(absolute salinity|TEOS)", re.I),
        re.compile(r"(dyn/cm|CGS).{0,15}instead of.{0,10}(Pa|SI)", re.I),
        re.compile(r"(g/m²|t/ha).{0,20}(without conversion|directly)", re.I),
        re.compile(r"(PERCENTAGE|percent).{0,15}(instead of|but).{0,15}(FRACTION|0-1)", re.I),
        re.compile(r"(fraction).{0,15}(instead of|but).{0,15}(percent)", re.I),
        re.compile(r"(mol/kgw|mg/L).{0,20}(forgot|convert|instead)", re.I),
        re.compile(r"(AREA_SKM).{0,20}(m²|km²)", re.I),
        re.compile(r"(mm/day|mm/s).{0,15}(assumes|but config|no conversion)", re.I),
        re.compile(r"(feet|centimetres).{0,15}instead of.{0,10}(metres|meters)", re.I),
        re.compile(r"(double.divided|divided.{0,5}again|re.?divided)", re.I),
    ]),
    ("IO_FORMAT", [
        re.compile(r"(file not found|cannot (locate|open|read)|missing file|no such file)", re.I),
        re.compile(r"(parse|parsing|read|column).{0,20}(error|fail|wrong|corrupt)", re.I),
        re.compile(r"(header|delimiter|separator|fixed.width|column.position|format)\b", re.I),
        re.compile(r"\.(csv|nc|netcdf|tif|shp|txt|dat|inp|nml|cfg|yaml|yml|json)\b.{0,30}(error|miss|wrong|format|corrupt|fail)", re.I),
        re.compile(r"(path.{0,10}(too long|exceed|72|256|limit|wrong|not found|invalid))", re.I),
        re.compile(r"(encoding|UTF|ISO|CRLF|line.ending|byte.order)", re.I),
        re.compile(r"file.?format|io.?error", re.I),
        re.compile(r"(column.{0,10}(off|align|position|shift|misread))", re.I),
        re.compile(r"(section.{0,10}(not found|missing|header))", re.I),
        re.compile(r"(indentation|whitespace|tab|syntax).{0,15}(error|wrong|invalid)", re.I),
        re.compile(r"(truncat|crop).{0,15}(name|string|path|field)", re.I),
        re.compile(r"(error.{0,5}(code|number|msg).{0,10}\d|Error \d+\b)", re.I),
        re.compile(r"(date|time).{0,15}(format|sequential|order|parse|invalid)", re.I),
        re.compile(r"(variable|attribute|dimension).{0,15}(not found|missing|wrong name)", re.I),
        re.compile(r"(NetCDF|HDF|GRIB).{0,15}(error|fail|cannot|missing)", re.I),
        # --- NEW: binary/runtime not found (exclude compilers -> BUILD) ---
        re.compile(r"(binary not (found|built|available))", re.I),
        re.compile(r"(DSSBATCH|HECRAS\w*).{0,10}not found", re.I),
        re.compile(r"(silently|silent).{0,10}(ignored|skip).{0,15}(keyword|key|param|event)", re.I),
        re.compile(r"(misspell|typo).{0,20}(key|keyword|variable|config|name)", re.I),
        re.compile(r"(unused keys|YAML key.{0,10}(misspell|wrong))", re.I),
        re.compile(r"(missing semicolon|unexpected end of file)", re.I),
        re.compile(r"(relative path|\.\./).{0,20}(cannot|not).{0,10}(resolv|find)", re.I),
        re.compile(r"(%root%|macro).{0,15}(doesn.t|not).{0,10}resolve", re.I),
        re.compile(r"(fill.?value|_FillValue|1e20|-9999|NODATA).{0,20}(not|mask|treat|mixed)", re.I),
        re.compile(r"(precision mismatch|single.precision.{0,10}double|double.{0,10}single)", re.I),
        re.compile(r"(decimal.?place|GRID_DECIMAL).{0,15}(match|wrong|don.t)", re.I),
        re.compile(r"(wrong.{0,5}(type|number).{0,10}(command|argument|arg))", re.I),
        re.compile(r"(TypeError|ValueError|AttributeError|KeyError).{0,10}(raised|during).{0,20}(yaml|config|input|initialization)", re.I),
    ]),
    ("NUMERICAL", [
        re.compile(r"\b(NaN|Inf|infinity)\b", re.I),
        re.compile(r"(overflow|underflow|blow.?up|diverg|instability|unstable)", re.I),
        re.compile(r"\bCFL\b|courant", re.I),
        re.compile(r"(convergence.{0,15}(fail|error|not)|non.?convergent)", re.I),
        re.compile(r"(numerical|numeric).{0,15}(error|instab|oscillat|diffusion)", re.I),
        re.compile(r"(timestep|time.step|dt).{0,20}(too (large|small)|reduce|CFL)", re.I),
        re.compile(r"BLOWUP|blow.?up|mass.?balance.{0,10}error", re.I),
        # --- NEW: checkerboard, negative thickness, oscillation, solver cycling ---
        re.compile(r"checkerboard.{0,10}pattern", re.I),
        re.compile(r"NEGATIVE THICKNESS", re.I),
        re.compile(r"(dry.wet|wet.dry).{0,10}(cycl|oscillat|toggle)", re.I),
        re.compile(r"(oscillat|bounce).{0,15}between.{0,15}(two|values|iterations)", re.I),
        re.compile(r"(relaxation factor|nOuterCorrector|nNonOrthogonal).{0,15}(too|insuffi)", re.I),
        re.compile(r"(Picard|JFNK|Newton).{0,15}(fail|exhaust|struggle|not converge)", re.I),
        re.compile(r"(solver|iteration).{0,15}(fail|not converge|exhaust|max.?iter)", re.I),
        re.compile(r"(residual|convergence).{0,10}(oscillat|not decreas|never)", re.I),
        re.compile(r"(singular matrix|ill.posed|ill.conditioned)", re.I),
        re.compile(r"(precision|float32).{0,15}(loss|limitation|difference)", re.I),
    ]),
    ("PARAMETER", [
        re.compile(r"(parameter|param).{0,20}(wrong|out.of.range|invalid|negative|too (high|low)|unrealistic)", re.I),
        re.compile(r"(default.{0,15}(wrong|inappropriate|value|too)|wrong.{0,10}default)", re.I),
        re.compile(r"(Ksat|Manning|albedo|LAI|roughness|porosity|van.Genuchten|CN2|alpha)\b.{0,20}(wrong|error|mismatch|too|negative)", re.I),
        re.compile(r"(coefficient|threshold|exponent).{0,20}(wrong|out.of|invalid|negative)", re.I),
        re.compile(r"(calibrat|sensitivity).{0,20}(param|wrong|error)", re.I),
        re.compile(r"(soil|vegetation|land.cover|crop).{0,20}(param|class|type).{0,20}(wrong|mismatch)", re.I),
        re.compile(r"(cultivar|variety|species|phenol).{0,20}(wrong|default|mismatch)", re.I),
        re.compile(r"(sign convention|negative.{0,10}(alpha|head|pressure))", re.I),
        re.compile(r"(lookup.?table|classification|IGBP|USGS).{0,20}(wrong|mismatch)", re.I),
        re.compile(r"(transpir|evapor|infiltr|runoff).{0,15}(too (high|low)|extreme|unrealistic).{0,20}(soil|param|defaul)", re.I),
        # --- NEW: domain-specific parameter patterns ---
        re.compile(r"(GPP|NPP|NEE|Reco|NEP).{0,20}(too (high|low)|much (high|low)|unrealistic|wrong)", re.I),
        re.compile(r"(SLA|specific leaf area|T_opt|Rh_Q10|Q10).{0,20}(too|mismatched|inappropriate|wrong)", re.I),
        re.compile(r"\b(\.epc|PFT|plant functional type)\b.{0,20}(wrong|default|transpos|mismatch)", re.I),
        re.compile(r"(allocation|alloc).{0,15}(ratio|carbon|wrong|transpos)", re.I),
        re.compile(r"(leaf.off|deciduous|evergreen).{0,15}(no|wrong|behav)", re.I),
        re.compile(r"(crop.?code|wrong.{0,5}row|CROPCOM)", re.I),
        re.compile(r"(WM|IM|DKSAT|SMCMAX|smidx_coef|gwflow_coef|jh_coef).{0,15}(too|wrong|small|large|high|low)", re.I),
        re.compile(r"(erosion.{0,10}coefficient|kd\b).{0,20}(sensitive|calibrat|too)", re.I),
        re.compile(r"(SOD|sediment oxygen demand).{0,15}(too high|set too)", re.I),
        re.compile(r"(Hazen.Williams|Darcy.Weisbach|C.factor|roughness.{0,5}(coefficient|height)).{0,20}(entered|instead|wrong|scale)", re.I),
        re.compile(r"(friction|manning).{0,10}(value|type).{0,10}(mismatch|wrong|used with)", re.I),
        re.compile(r"(Clausius.Clapeyron|beta_clapeyron|pressure melting).{0,15}(wrong|slope)", re.I),
        re.compile(r"(coefsound|speed of sound).{0,15}(too high|unrealistic)", re.I),
        re.compile(r"(recession|baseflow).{0,10}(coefficient|coef).{0,10}(too|wrong)", re.I),
        re.compile(r"\b(rx0|Beckmann|bathymetry).{0,15}(exceeds|steep|safe threshold)", re.I),
        re.compile(r"(fmc|foliar moisture).{0,15}(too low|wrong|set)", re.I),
        re.compile(r"(scenario|fuel.?model).{0,15}(wrong|value|mismatch)", re.I),
        re.compile(r"(f_bedload|Np_water|C0_percent|theta_water|coeff_theta).{0,15}(set|too|wrong)", re.I),
        re.compile(r"(planting date|sowing date).{0,15}(wrong|season)", re.I),
        re.compile(r"(GDD|growing degree).{0,15}(slow|accumulation|Tbase)", re.I),
        re.compile(r"(pedotransfer|Cosby).{0,15}(wrong|incorrect)", re.I),
        re.compile(r"(lapse rate|temperature correction).{0,15}(wrong|wildly)", re.I),
        re.compile(r"(Volatilization|C/N ratio|organic.{0,5}N).{0,15}(100%|slow pool|too)", re.I),
        re.compile(r"(GwLoss|groundwater loss).{0,15}(drain|too)", re.I),
        re.compile(r"(max.fire.periods).{0,15}(too low|set too)", re.I),
        re.compile(r"(inf_upper_bound|inf_damping|inflation).{0,15}(grow|without|too)", re.I),
    ]),
    ("CONFIGURATION", [
        re.compile(r"(config|namelist|setting|option|flag|switch).{0,20}(wrong|missing|invalid|error)", re.I),
        re.compile(r"(TRUE|FALSE|enabled?|disabled?).{0,20}(wrong|should|must)", re.I),
        re.compile(r"(physics.{0,10}(option|combo|combination|selection))", re.I),
        re.compile(r"\.(nml|cfg|ini|conf|prj)\b.{0,20}(error|wrong|miss)", re.I),
        re.compile(r"(--conf|resource.?path|working.?directory).{0,20}(miss|wrong|not)", re.I),
        re.compile(r"(model.{0,10}(structure|scheme|method).{0,10}(select|wrong|invalid))", re.I),
        # --- NEW: disabled by default, mode mismatch, silent config issues ---
        re.compile(r"(disabled|off|0)\s+by\s+default", re.I),
        re.compile(r"(mode|vegmode|physics.mode).{0,15}(population|cohort|individual|wrong)", re.I),
        re.compile(r"(hydro_model_only|ctem_on|dynamicFloodPlain).{0,5}(=|set to).{0,10}(yes|false|False|0|\.false)", re.I),
        re.compile(r"SPITFIRE.{0,15}(disabled|mode.{0,5}=.{0,5}0)", re.I),
        re.compile(r"(OMP_NUM_THREADS|MPI).{0,15}(not set|wrong|mismatch|must equal)", re.I),
        re.compile(r"(AddVelocity|LAYERED keyword|DDT).{0,10}(not set|not enabled|missing)", re.I),
        re.compile(r"(stagger.?point|rho.data|u.point).{0,15}(wrong|boundary|mismatch)", re.I),
        re.compile(r"(calendar|noleap|gregorian|360.day).{0,15}(mismatch|drift|wrong)", re.I),
        re.compile(r"(NUOPC|standard_name|field name).{0,15}(don.t match|mismatch|typo)", re.I),
        re.compile(r"(periodic boundary).{0,15}(not configured|missing)", re.I),
        re.compile(r"(CLOCKWISE|COUNTER.CLOCKWISE|corner.{0,5}coord).{0,15}(wrong|order)", re.I),
        re.compile(r"(MMINLU|land.?cover.?table).{0,15}(doesn.t match|wrong|mismatch)", re.I),
        re.compile(r"forcing_timestep.{0,15}(not.{0,10}(multiple|integer)|mismatch)", re.I),
        re.compile(r"(Cycle|BCPressure|stress period).{0,20}(defined after|order|before)", re.I),
        re.compile(r"(closed.{0,10}boundar|no outlet|FluxConst.{0,5}=.{0,5}0)", re.I),
        re.compile(r"(GWBASESWCRT|BMI.{0,5}set_value).{0,15}(silently|overwrite|no effect)", re.I),
        re.compile(r"(WET_DRY).{0,15}(inconsistent|enabled but)", re.I),
        re.compile(r"(CONCEN source|source type).{0,15}(no effect|no external)", re.I),
        re.compile(r"(hysteresis|simple controls).{0,15}(no|oscillat|toggle)", re.I),
        re.compile(r"(output_resolution).{0,15}(must be|evenly|divisible)", re.I),
    ]),
    ("SPATIAL", [
        re.compile(r"\b(CRS|projection|EPSG|UTM|WGS.?84|Gauss.?Kruger)\b", re.I),
        re.compile(r"(spatial|grid|mesh|resolution).{0,20}(mismatch|wrong|error|coarse)", re.I),
        re.compile(r"(shapefile|raster|polygon|catchment|basin|watershed).{0,20}(wrong|miss|error)", re.I),
        re.compile(r"(coordinate|lat|lon|longitude|latitude).{0,20}(wrong|mismatch|outside)", re.I),
        re.compile(r"(DEM|elevation|bathymetr|topograph).{0,20}(wrong|error|miss|invert)", re.I),
        re.compile(r"(regrid|interpolat|resample).{0,20}(error|wrong|fail)", re.I),
        re.compile(r"(0 (features|glaciers|cells|points)|no (intersection|overlap))", re.I),
        re.compile(r"(flow.?direction|D8|drainage|network).{0,20}(wrong|error|cycle)", re.I),
        # --- NEW: mesh/grid issues, domain decomposition, transposed grids ---
        re.compile(r"(grid.{0,5}(transpos|shape|xy.order|ij.order|rows.{0,5}column|swapped))", re.I),
        re.compile(r"(domain decomposition).{0,10}(error|cannot)", re.I),
        re.compile(r"(depress|pit|sink).{0,15}(trap|no.{0,5}(rout|drain|outlet))", re.I),
        re.compile(r"(outlet|edge).{0,15}(not connect|disconnect|no.{0,5}path)", re.I),
        re.compile(r"(gap|hole).{0,10}(mesh|boundary|fracture|particle)", re.I),
        re.compile(r"(0°|360°|longitude).{0,15}(seam|discontinu|boundary|wrap)", re.I),
        re.compile(r"(diminfo|regional).{0,15}(instead of|wrong|global)", re.I),
        re.compile(r"(rotated.{0,5}90|flipped|north.up|south.up)", re.I),
        re.compile(r"(padded.{0,10}(grid|rectangular)|zeros.{0,10}around)", re.I),
        re.compile(r"(delineat|watershed.?area).{0,15}(much larger|much smaller|2x|0\.5x)", re.I),
        re.compile(r"(fracture|subdomain).{0,15}(outside|extend|missing)", re.I),
        re.compile(r"(centroid.based|grid cell.{0,10}(>|fraction.{0,5}>).{0,5}100)", re.I),
        re.compile(r"(gravity).{0,15}(enabled|acts).{0,15}(plan.view|horizontal|2D)", re.I),
        re.compile(r"(slope|tanslope).{0,10}(zero|missing|unrealistic)", re.I),
        re.compile(r"(uniform.{0,10}(K|slope|forcing|IC).{0,10}(uniform|spatially invariant))", re.I),
    ]),
    ("INITIALIZATION", [
        re.compile(r"(spinup|spin.up|spin.?down).{0,20}", re.I),
        re.compile(r"(initial.{0,10}(condition|state|value|profile|temperature))", re.I),
        re.compile(r"(warm.?start|cold.?start|restart)", re.I),
        re.compile(r"(equilibri|equilibrat|transient.{0,10}(start|initial))", re.I),
        re.compile(r"(first (timestep|year|day|step))", re.I),
        re.compile(r"(water.?table|pressure.?head|soil.?moisture).{0,15}initial", re.I),
        # --- NEW: initial content defaults, antecedent ignored, initial water/snow ---
        re.compile(r"(initial.{0,15}(water|snow|moisture|NO3|SH2O|SWE|storage|saturation)).{0,20}(default|exceed|zero|wrong|too)", re.I),
        re.compile(r"(antecedent|prior.{0,5}(moisture|condition)).{0,15}(ignored|not|default)", re.I),
        re.compile(r"(start.{0,5}(bone.dry|dry|saturated|empty)|initial.{0,10}(zero|uniform))", re.I),
        re.compile(r"(IWU|initial.water.use).{0,15}(set to|0|100)", re.I),
        re.compile(r"(snowheight|initial snow).{0,10}(is zero|zero and)", re.I),
        re.compile(r"(phase fraction|alpha\.water).{0,15}(uniform 0|initialized.{0,10}(0|zero))", re.I),
        re.compile(r"(surface mass balance).{0,10}(=.{0,3}0| zero).{0,15}(ice.free|instead of negative)", re.I),
        re.compile(r"(HydroStaticPatch|RefPatch).{0,15}(bottom|Value sets)", re.I),
        re.compile(r"(silently.{0,5}clamp|silent.{0,5}reset).{0,15}(SH2O|SAT|initial|range)", re.I),
    ]),
    ("COUPLING", [
        re.compile(r"(coupl|interface|handoff|hand.off).{0,20}(error|mismatch|fail|wrong)", re.I),
        re.compile(r"(double.?count|overlap).{0,15}(process|flux|mass)", re.I),
        re.compile(r"(boundary.{0,10}(condition|forcing|input)).{0,15}(mismatch|wrong)", re.I),
        re.compile(r"(upstream|downstream).{0,15}(mismatch|wrong|interface)", re.I),
        re.compile(r"(temporal|spatial).{0,10}(mismatch|misalign).{0,15}(coupl|model|component)", re.I),
        # --- NEW: double-counting between models, component receives zeros ---
        re.compile(r"(double.count|both.{0,10}(VIC|model).{0,10}(and|also).{0,10}(compute|simulat))", re.I),
        re.compile(r"(component|model).{0,10}receives.{0,10}(all zeros|fill values|no data)", re.I),
        re.compile(r"(VIC|model).{0,20}(also|already).{0,10}(compute|simulat).{0,10}(ET|melt|snow|runoff)", re.I),
        re.compile(r"(adding.{0,10}(OGGM|glacier|model).{0,10}(melt|output).{0,15}(VIC|discharge|too high))", re.I),
        re.compile(r"(BMI|framework).{0,15}(non.compliant|reject|31 BMI)", re.I),
        re.compile(r"(cropland|water body).{0,15}(cell|pixel).{0,15}(should use|not filtered|wrong model)", re.I),
        re.compile(r"(365x faster|desynchronize|one.*runs.*faster)", re.I),
    ]),
    ("BUILD", [
        re.compile(r"(compil|build|link|linker|cmake|make\b|Makefile)", re.I),
        re.compile(r"(library|depend|header|include|\.so|\.a\b|\.dll|\.lib)", re.I),
        re.compile(r"(undefined reference|symbol|missing module|import.?error)", re.I),
        re.compile(r"(gcc|gfortran|ifort|mpif90|mpicc)", re.I),
        re.compile(r"(install|pip|conda|package).{0,15}(fail|error|miss)", re.I),
        # --- NEW: package not found in Julia/R, numpy compatibility ---
        re.compile(r"(Package .+ not found in Julia|could not find function.{0,20}(Package|library) not loaded)", re.I),
        re.compile(r"(numpy|numba).{0,10}(2\.0|API|compat)", re.I),
        re.compile(r"(NotImplementedError|pp\.Units).{0,20}(raised|set to|other than)", re.I),
    ]),
    ("PLATFORM", [
        re.compile(r"(Windows|Linux|Mac|Wine|PE32|ELF).{0,20}(error|fail|compat|issue)", re.I),
        re.compile(r"(backslash|path.?separator|case.?sensitive|file.?encoding)", re.I),
        re.compile(r"(CRLF|line.?ending|carriage.?return)", re.I),
        re.compile(r"(interpreter|patchelf|ld.linux)", re.I),
        # --- NEW: Wine prefix, .exe on linux, wine errors ---
        re.compile(r"(wine.{0,5}(prefix|wineboot|is not|could not)|\.exe.{0,10}(Windows|binary))", re.I),
        re.compile(r"\.NET.{0,10}runtime.{0,10}not (found|installed)", re.I),
    ]),
    ("OUTPUT", [
        re.compile(r"(output.{0,15}(unit|wrong|zero|miss|empty|interpret|variable|file))", re.I),
        re.compile(r"(accumulat|rate|instantaneous).{0,15}(vs|versus|instead|mismatch)", re.I),
        re.compile(r"(metric|NSE|KGE|RMSE|R²|r²|bias).{0,15}(wrong|unexpected|negative|zero|poor)", re.I),
        re.compile(r"(no output|empty output|zero output|missing output|produces no)", re.I),
        re.compile(r"(discharge|runoff|streamflow|yield|GPP|ET|carbon flux).{0,15}(zero|all zero|missing)", re.I),
        re.compile(r"(perturbation|base state|theta|potential temp).{0,20}(not|forgot|miss|add)", re.I),
        re.compile(r"(budget|balance).{0,15}(not clos|imbalanc|gap|miss)", re.I),
        # --- NEW: broad model result patterns ---
        re.compile(r"(unrealistically|unrealistic).{0,15}(high|low|fast|slow|large|small|wide|narrow|long|cold|warm|hot|strong|weak)", re.I),
        re.compile(r"(too (high|low|fast|slow|warm|cold|strong|weak|peaked|diffuse|rapid|deep|shallow)).{0,25}(than (expected|observed|literature))", re.I),
        re.compile(r"(systematically|persistent).{0,10}(over|under|too|bias|offset|drift)", re.I),
        re.compile(r"\bPBIAS\b.{0,15}(>|exceed|\+/|100%|50%)", re.I),
        re.compile(r"(validation|R²|NSE|pearson).{0,15}(terrible|near 0|zero|negative|\-9999)", re.I),
        re.compile(r"(flat.{0,5}(hydrograph|line|temperature|profile)|no.{0,5}(response|flood|runoff|flow|drainage|seasonal|effect|erosion|wave|fire))", re.I),
        re.compile(r"(zero.{0,5}(discharge|runoff|yield|GPP|ET|fire|erosion|sediment|baseflow|snow|inundation|velocity|interflow))", re.I),
        re.compile(r"(all.{0,5}(zero|identical|same)|always.{0,5}(zero|constant|at)|permanently.{0,5}(near|at))", re.I),
        re.compile(r"(no.{0,5}(canopy|snow|veg|leaf|ice|stratification|bifurcation|growth|attenuation).{0,10}(effect|accumulat|develop|form|occurs))", re.I),
        re.compile(r"(never.{0,10}(reach|develop|trigger|converge|form|mature|cross|harvest))", re.I),
        re.compile(r"(monotonically|increasing without|accumulate.{0,5}indefinit)", re.I),
        re.compile(r"(drops to zero|collapses to|goes to zero).{0,15}(during|between|after|within)", re.I),
        re.compile(r"(HWAH|HWAM|yield).{0,5}(=|is).{0,5}0", re.I),
        re.compile(r"(peak.{0,10}(early|late|shifted|timing|wrong|clipped)|timing.{0,10}(wrong|shifted|off))", re.I),
        re.compile(r"(constant.{0,10}(at|0|SST|albedo)|SST.{0,10}constant)", re.I),
        re.compile(r"(reversed|upstream|wrong direction|flows.{0,5}(uphill|inward|backward))", re.I),
        re.compile(r"(exceeds.{0,10}(observed|precipitation|simulation duration|physical|100))", re.I),
        re.compile(r"(visible.{0,5}(seam|discontinu|artifact)|half.grid.cell.{0,5}offset)", re.I),
        re.compile(r"(ACCUMULATED|cumulative).{0,10}(since|not per.timestep)", re.I),
        re.compile(r"(water.{0,5}age|water quality).{0,10}(exceed|zero|remains)", re.I),
        re.compile(r"(carbon|water|energy|mass|nitrogen).{0,10}(balance|budget).{0,10}(fail|violat|error|drift|not equal)", re.I),
        re.compile(r"(boundary.{0,5}artifact|stripe|discontinuit).{0,10}(domain|edge|boundary)", re.I),
        re.compile(r"(bore|spurious|phantom|artifact|ghost).{0,10}(current|wave|ice|growth|oscillat)", re.I),
        re.compile(r"(disk fills|output.{0,5}directory.{0,5}grows)", re.I),
        re.compile(r"(head.{0,5}statistic|mean.{0,5}head).{0,10}(extreme|negative|\-1e30|HDRY)", re.I),
        re.compile(r"(all layers|every layer).{0,10}(identical|same)", re.I),
        re.compile(r"(pressure gradient|pressure field).{0,15}(wrong|error|spurious|near steep)", re.I),
    ]),
    ("RUNTIME", [
        re.compile(r"(crash|segfault|SIGSEGV|SIGTERM|SIGKILL|abort|core dump)", re.I),
        re.compile(r"(memory|OOM|out.of.memory|killed)", re.I),
        re.compile(r"(exit.?code|return.?code|signal).{0,10}\d", re.I),
        re.compile(r"(timeout|time.?out|exceed.{0,10}time)", re.I),
        re.compile(r"(hang|freeze|infinite.?loop|stuck)", re.I),
        # --- NEW: extremely slow, appears hung, 100x longer ---
        re.compile(r"(extremely|very|incredibly).{0,5}slow", re.I),
        re.compile(r"(10x|100x|1000x).{0,10}(longer|slower|more time)", re.I),
        re.compile(r"(appears hung|waiting for.{0,10}(MPI|sync))", re.I),
        re.compile(r"(minutes per timestep|hours for.{0,10}(simple|small))", re.I),
        re.compile(r"(wall.clock|runtime|simulation time).{0,15}(10x|100x|longer than)", re.I),
        re.compile(r"(timestep.{0,10}(repeatedly cut|collapse|thrash))", re.I),
        re.compile(r"(Segmentation fault|array bounds violation)", re.I),
        re.compile(r"(STOP \d+|exits? immediately|prints.{0,10}banner.{0,10}exits?)", re.I),
    ]),
]

def extract_text(item, field_names):
    """Extract text from a triplet field, handling both nested dict and string formats."""
    if not isinstance(item, dict):
        return ""
    keys_lower = {k.lower(): k for k in item}
    for fn in field_names:
        if fn in keys_lower:
            val = item[keys_lower[fn]]
            if isinstance(val, str):
                return val
            if isinstance(val, dict):
                # Try common sub-fields
                for subkey in ["description", "root_cause", "explanation", "action", "error_pattern"]:
                    if subkey in val and val[subkey]:
                        return str(val[subkey])
                # Concatenate all string values
                parts = [str(v) for v in val.values() if isinstance(v, str) and v]
                return " ".join(parts)
            if val is None:
                return ""
            return str(val)
    return ""

def classify_triplet(symptom_text, diagnosis_text):
    """Classify a triplet by failure category. Check diagnosis first (root cause), then symptom."""
    combined = diagnosis_text + " " + symptom_text
    # Also check the failure_domain field if present
    for category, patterns in CATEGORY_RULES:
        for pat in patterns:
            if pat.search(combined):
                return category
    return "OTHER"


# ---- from analysis_4_decision_points.py (sha256 a5beee2c872d0ef5)
VALID_CATEGORIES = {
    "FORCING_SOURCE", "UNIT_SYSTEM", "SPATIAL_DOMAIN", "TEMPORAL_CONFIG",
    "PARAMETER_SELECTION", "PHYSICS_OPTIONS", "OUTPUT_CONFIG",
    "VALIDATION_STRATEGY", "DATA_PREPROCESSING", "BOUNDARY_CONDITIONS", "OTHER",
}

PREFLIGHT_DECISION_MAP = {
    "FORCING_SOURCE": {
        "heuristics": 12,
        "examples": ["select reanalysis product", "choose station vs gridded", "select emission scenario"],
    },
    "UNIT_SYSTEM": {
        "heuristics": 10,
        "examples": ["precipitation unit check", "temperature scale check", "pressure unit check"],
    },
    "SPATIAL_DOMAIN": {
        "heuristics": 8,
        "examples": ["CRS selection", "resolution selection", "domain extent"],
    },
    "TEMPORAL_CONFIG": {
        "heuristics": 7,
        "examples": ["timestep selection", "spinup duration", "calendar type"],
    },
    "PARAMETER_SELECTION": {
        "heuristics": 11,
        "examples": ["soil database selection", "vegetation classification", "PFT mapping"],
    },
    "PHYSICS_OPTIONS": {
        "heuristics": 9,
        "examples": ["ET scheme", "snow model", "routing method"],
    },
    "OUTPUT_CONFIG": {
        "heuristics": 6,
        "examples": ["output format", "variable selection", "accumulation vs rate"],
    },
    "VALIDATION_STRATEGY": {
        "heuristics": 5,
        "examples": ["metric selection", "observation dataset", "comparison period"],
    },
    "DATA_PREPROCESSING": {
        "heuristics": 4,
        "examples": ["gap-filling method", "QC threshold", "interpolation method"],
    },
    "BOUNDARY_CONDITIONS": {
        "heuristics": 3,
        "examples": ["BC type", "nesting strategy", "lateral inflow source"],
    },
}


"""SWAN keyword tables (SWAN Cycle III v41.51 user manual, swanuse.pdf).

SWAN keywords are written in the manual in mixed case: the upper-case part is
the mandatory prefix, the lower-case part may be omitted (manual App. B).
For example 'BOUnd' may be written BOU, BOUN or BOUND.
"""

# Output quantities accepted by BLOCK / TABLE (manual 4.6.2, p. 99-101).
QUANTITIES = """
HSign HSWEll DIR PDIR TDIR TM01 RTM01 RTP TPS PER RPER TMM10 RTMM10 TM02 FSPR
DSPR QP DEPth WATLev BOTLev VEL FRCoef WIND AICE HICE HBIG PROPAgat PROPXy
PROPTheta PROPSigma GENErat GENWind REDIst REDQuad REDTriad DISSip DISBot
DISSUrf DISWcap DISSWell DISVeg DISMud DISIce RADStr QB GAMMA TRAnsp FORce
UBOT URMS TMBOT WLENgth LWAVP STEEpness BFI NPLants DHSign DRTM01 LEAK TIME
TSEC XP YP DIST SETUP PTHSign PTRTP PTWLEN PTDIR PTDSPR PTWFRAC PTSTEEpne
PARTITion
""".split()

# Processes that OFF can switch off (manual 4.5.4, OFF).
OFF_PROCESSES = {
    # spec name : (manual keyword, canonical spelling we write)
    "windgrowth": ("WINDGrowth", "WINDG"),
    "quadrupl": ("QUADrupl", "QUAD"),
    "wcapping": ("WCAPping", "WCAP"),
    "breaking": ("BREaking", "BREA"),
    "refrac": ("REFrac", "REFRAC"),
    "fshift": ("FSHift", "FSHIFT"),
    "bndchk": ("BNDCHK", "BNDCHK"),
}

# Leading command keywords: manual spelling and our default spelling.
COMMANDS = {
    "PROJECT": ("PROJect", "PROJ"),
    "SET": ("SET", "SET"),
    "MODE": ("MODE", "MODE"),
    "COORD": ("COORDinates", "COORD"),
    "CGRID": ("CGRID", "CGRID"),
    "READGRID": ("READgrid", "READ"),
    "INPGRID": ("INPgrid", "INPGRID"),
    "READINP": ("READinp", "READINP"),
    "WIND": ("WIND", "WIND"),
    "ICE": ("ICE", "ICE"),
    "BOUND": ("BOUnd", "BOUN"),
    "BOUNDSPEC": ("BOUndspec", "BOUN"),
    "INITIAL": ("INITial", "INIT"),
    "GEN": ("GEN", "GEN"),
    "BREAKING": ("BREaking", "BREA"),
    "FRICTION": ("FRICtion", "FRIC"),
    "TRIAD": ("TRIad", "TRIAD"),
    "VEGETATION": ("VEGEtation", "VEGE"),
    "MUD": ("MUD", "MUD"),
    "SICE": ("SICE", "SICE"),
    "OFF": ("OFF", "OFF"),
    "SCAT": ("SCAT", "SCAT"),
    "OBSTACLE": ("OBSTacle", "OBST"),
    "SETUP": ("SETUP", "SETUP"),
    "DIFFRACTION": ("DIFFRACtion", "DIFFRAC"),
    "NUMERIC": ("NUMeric", "NUM"),
    "CURVE": ("CURve", "CURVE"),
    "POINTS": ("POINts", "POINTS"),
    "TABLE": ("TABle", "TABLE"),
    "SPECOUT": ("SPECout", "SPEC"),
    "BLOCK": ("BLOck", "BLOCK"),
    "FRAME": ("FRAme", "FRAME"),
    "NGRID": ("NGRid", "NGRID"),
    "NESTOUT": ("NESTout", "NESTOUT"),
    "BOUNDNEST1": ("BOUndnest1", "BOUN"),
    "TEST": ("TEST", "TEST"),
    "COMPUTE": ("COMPute", "COMPUTE"),
    "STOP": ("STOP", "STOP"),
}


# Option keywords whose spelling can be set in layout.keywords.
SUBWORDS = {
    "CONSTANT": ("CONstant", "CON"),
    "VARIABLE": ("VARiable", "VAR"),
    "EXCEPTION": ("EXCeption", "EXC"),
    "LAYOUT": ("LAYout", "LAYOUT"),
}


def is_abbrev(word: str, manual: str) -> bool:
    """True if `word` is a legal spelling of manual keyword `manual`."""
    # mandatory part is the leading run of non-lower-case characters
    i = 0
    while i < len(manual) and not manual[i].islower():
        i += 1
    mandatory = manual[:i]
    w = word.upper()
    if not w.startswith(mandatory.upper()):
        return False
    # A prefix of the full keyword is the documented rule. A word that runs past
    # the full keyword (TRIADS for TRIad) also works: the Haringvliet reference
    # run used it and its .prt shows triads switched on.
    return manual.upper().startswith(w) or w.startswith(manual.upper())


def check_quantity(q: str) -> bool:
    return any(is_abbrev(q, m) for m in QUANTITIES)

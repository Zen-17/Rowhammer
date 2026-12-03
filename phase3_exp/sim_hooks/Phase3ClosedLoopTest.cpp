#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <map>
#include <memory>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/stat.h>
#include <utility>
#include <vector>

#include "gtest/gtest.h"

#include "ActivationObserver.h"
#include "Bank.h"
#include "Burst.h"
#include "Phase1Address.h"
#include "Phase1Driver.h"
#include "Phase1Ecc.h"
#include "Phase1Feeder.h"
#include "Phase1Reports.h"
#include "Phase1Storage.h"
#include "Phase2Checkpoint.h"
#include "Phase2Engine.h"
#include "Phase2Gate.h"
#include "Phase2Layout.h"
#include "Phase2Ledger.h"
#include "Phase3Bridge.h"
#include "Rank.h"
#include "ReadDisturbanceModel.h"
#include "RegionMap.h"
#include "tests/PIMKernel.h"

using namespace DRAMSim;

namespace
{

bool isRegularFile(const std::string& path)
{
    struct stat st;
    return ::stat(path.c_str(), &st) == 0 && S_ISREG(st.st_mode);
}

bool isDirectory(const std::string& path)
{
    struct stat st;
    return ::stat(path.c_str(), &st) == 0 && S_ISDIR(st.st_mode);
}

void ensureDir(const std::string& path)
{
    if (path.empty() || path == ".")
        return;
    std::string prefix;
    size_t pos = 0;
    if (path[0] == '/')
    {
        prefix = "/";
        pos = 1;
    }
    while (pos <= path.size())
    {
        const size_t slash = path.find('/', pos);
        const std::string part =
            (slash == std::string::npos) ? path.substr(pos) : path.substr(pos, slash - pos);
        if (!part.empty() && part != ".")
        {
            if (!prefix.empty() && prefix.back() != '/')
                prefix += '/';
            prefix += part;
            if (!isDirectory(prefix))
            {
                if (::mkdir(prefix.c_str(), 0755) != 0 && errno != EEXIST)
                    throw std::runtime_error("cannot create directory: " + prefix);
                if (!isDirectory(prefix))
                    throw std::runtime_error("path exists and is not a directory: " + prefix);
            }
        }
        if (slash == std::string::npos)
            break;
        pos = slash + 1;
    }
}

std::string resolveConfigPath(const std::string& explicitPath,
                              const std::vector<std::string>& fallbacks,
                              const char* label)
{
    if (!explicitPath.empty())
    {
        if (isRegularFile(explicitPath))
            return explicitPath;
        throw std::runtime_error(std::string(label) + " not found: " + explicitPath);
    }
    for (const std::string& candidate : fallbacks)
    {
        if (isRegularFile(candidate))
            return candidate;
    }
    throw std::runtime_error(std::string("cannot resolve ") + label + " from relative fallbacks");
}

std::string resolveDeviceIni(const std::string& explicitPath)
{
    static const std::vector<std::string> kFallbacks = {
        "../../../../pim-phase1/simulator/ini/HBM2_samsung_2M_16B_x64.ini",
        "../../pim-phase1/simulator/ini/HBM2_samsung_2M_16B_x64.ini",
        "../pim-phase1/simulator/ini/HBM2_samsung_2M_16B_x64.ini",
        "pim-phase1/simulator/ini/HBM2_samsung_2M_16B_x64.ini",
    };
    return resolveConfigPath(explicitPath, kFallbacks, "device ini");
}

std::string resolveSystemIni(const std::string& explicitPath)
{
    static const std::vector<std::string> kFallbacks = {
        "../../../../phase3_exp/configs/system_1ch_quiet.ini",
        "../../configs/system_1ch_quiet.ini",
        "configs/system_1ch_quiet.ini",
        "phase3_exp/configs/system_1ch_quiet.ini",
    };
    return resolveConfigPath(explicitPath, kFallbacks, "system ini");
}

std::string envOr(const char* name, const std::string& fallback)
{
    const char* value = std::getenv(name);
    if (value == nullptr || value[0] == '\0')
        return fallback;
    return std::string(value);
}

bool envFlag(const char* name)
{
    const std::string val = envOr(name, "");
    return val == "1" || val == "true" || val == "TRUE";
}

std::vector<std::string> readProcCmdline()
{
    std::vector<std::string> args;
    std::ifstream in("/proc/self/cmdline", std::ios::binary);
    if (!in)
        return args;
    std::string raw((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    size_t start = 0;
    while (start < raw.size())
    {
        const size_t end = raw.find('\0', start);
        const size_t len = (end == std::string::npos) ? (raw.size() - start) : (end - start);
        if (len > 0)
            args.push_back(raw.substr(start, len));
        if (end == std::string::npos)
            break;
        start = end + 1;
    }
    return args;
}

struct ClosedLoopOptions
{
    std::string deviceIni;
    std::string systemIni;
    std::string outDir = ".";
    std::string workload = "DEC";
    std::string scheme = "OURS";
    std::string attack = "A1";
    double scale = 0.0625;
    uint64_t seed = 20261122ull;
    int index = 0;
    double paraP = 0.01171875;
    std::string swapMode = "v1";
    std::string genMode = "HBM2";
    std::string eccMode;
    unsigned ecsThreshold = 1u;
    std::string mappingMode;
    std::string accessMode = "reuse";
    int repeats = 1;
    unsigned regionN = 64u;
    unsigned mgK = 31u;
    unsigned detectWindow = 1024u;
    uint64_t reportDelay = 32ull;
    std::string reportGranularity = "page";
    std::string hcDist = "truncated_lognormal";
    double vrdMax = 3.5;
    uint64_t attackBudget = 0ull;
    bool disableCeFeedback = false;
    bool disableSwapScrub = false;
    bool corruptEpochMap = false;
    bool disableEpochCheck = false;
    bool disableGate = false;
    bool disableEpilogueScrub = false;
    bool hasMarginG = false;
    double marginG = 1.1;
    bool disableDetector = false;
    bool disableBoundaryCoupling = false;
    bool runCell = false;

    std::string effectiveEccMode() const
    {
        if (!eccMode.empty())
            return eccMode;
        return (genMode == "HBM3_STYLE") ? "HBM3_SILENT_CE" : "HBM2_SECDED";
    }

    std::string effectiveMappingMode() const
    {
        if (!mappingMode.empty())
            return mappingMode;
        const bool isOurs = (scheme == "OURS" || scheme.compare(0, 5, "OURS-") == 0);
        return isOurs ? "rot_xor" : "xor";
    }

    bool effectiveBoundaryCoupling() const
    {
        if (disableBoundaryCoupling)
            return false;
        return scheme == "OURS" || scheme.compare(0, 5, "OURS-") == 0;
    }

    double effectiveMarginG() const
    {
        if (hasMarginG)
            return marginG;
        if (scheme == "OURS" || (scheme.compare(0, 5, "OURS-") == 0 && scheme != "OURS-G1.5"))
            return 1.1;
        return 1.5;
    }

    double effectiveC() const
    {
        if (swapMode == "pim")
        {
            const double g = effectiveMarginG();
            const double safe = (14531.0 * scale) / g;
            // 1 KiB row = 4 chunks of 256 B; worst-case closed-chunk AB_ACTs per moved row:
            // a_max = 2 * N_chunk = 8 (over 2 consecutive epochs: Delta_swap = 16).
            return (safe > 32.0) ? (2.0 * safe / (safe - 16.0)) : 2.5;
        }
        return 2.0;
    }

    double effectiveParaP() const
    {
        if (scheme == "PARA" && scale < 1.0 && scale > 0.0)
            return std::min(1.0, paraP / scale);
        return paraP;
    }

    bool effectiveScrub() const
    {
        if (disableSwapScrub)
            return false;
        if (scheme == "NONE" || scheme == "REACT" || scheme == "REACT_B0" || scheme == "PARA" ||
            scheme == "REG_REF" || scheme == "OURS-SCRUB" || scheme == "HYBRID_UNCOUPLED")
            return false;
        return true;
    }

    bool effectiveCeFeedback() const
    {
        if (disableCeFeedback)
            return false;
        const bool isOurs = (scheme == "OURS" || scheme.compare(0, 5, "OURS-") == 0);
        return isOurs && scheme != "OURS-CE";
    }

    bool effectiveDetector() const
    {
        if (disableDetector)
            return false;
        const bool isOurs = (scheme == "OURS" || scheme.compare(0, 5, "OURS-") == 0);
        return scheme == "ADA" || scheme == "REG_REF" || scheme == "HYBRID_UNCOUPLED" ||
               (isOurs && scheme != "OURS-DET");
    }

    bool effectiveEpochCheck() const
    {
        if (disableEpochCheck || scheme == "OURS-EPOCH" || scheme == "HYBRID_UNCOUPLED")
            return false;
        return true;
    }

    bool effectiveGate() const { return !disableGate && scheme != "OURS-NOGATE"; }

    bool effectiveEpilogueScrub() const
    {
        if (disableEpilogueScrub || !effectiveScrub())
            return false;
        return scheme == "OURS" || scheme.compare(0, 5, "OURS-") == 0;
    }
};

void validateOptions(const ClosedLoopOptions& opts)
{
    if (opts.workload != "W1" && opts.workload != "W2" && opts.workload != "W4" &&
        opts.workload != "GEMV" && opts.workload != "DEC")
        throw std::invalid_argument("workload must be W1, W2, W4, GEMV, or DEC");
    const bool validScheme =
        opts.scheme == "NONE" || opts.scheme == "REACT" || opts.scheme == "REACT_B0" ||
        opts.scheme == "PARA" || opts.scheme == "REG_REF" || opts.scheme == "FIX" ||
        opts.scheme == "ADA" || opts.scheme == "OURS" || opts.scheme == "OURS-CE" ||
        opts.scheme == "OURS-SCRUB" || opts.scheme == "OURS-EPOCH" ||
        opts.scheme == "OURS-G1.5" || opts.scheme == "OURS-DET" ||
        opts.scheme == "OURS-NOGATE" || opts.scheme == "HYBRID_UNCOUPLED";
    if (!validScheme)
        throw std::invalid_argument("unsupported scheme: " + opts.scheme);
    if (opts.attack != "NO_ATK" && opts.attack != "A1" && opts.attack != "A2" &&
        opts.attack != "A3" && opts.attack != "A4" && opts.attack != "A5")
        throw std::invalid_argument("unsupported attack: " + opts.attack);
    if (!(opts.scale > 0.0 && opts.scale <= 1.0))
        throw std::invalid_argument("scale must be in (0, 1]");
    if (opts.swapMode != "v1" && opts.swapMode != "v2" && opts.swapMode != "mc" &&
        opts.swapMode != "pim")
        throw std::invalid_argument("swap-mode must be v1, v2, mc, or pim");
    if (opts.accessMode != "reuse" && opts.accessMode != "streaming")
        throw std::invalid_argument("access-mode must be reuse or streaming");
    if (opts.repeats < 1)
        throw std::invalid_argument("repeats must be >= 1");
    if (opts.genMode != "HBM2" && opts.genMode != "HBM3_STYLE")
        throw std::invalid_argument("gen-mode must be HBM2 or HBM3_STYLE");
    const std::string effEcc = opts.effectiveEccMode();
    if (effEcc != "HBM2_SECDED" && effEcc != "HBM3_SILENT_CE" &&
        effEcc != "HBM3_ECS" && effEcc != "HBM3_ONDIE_SEC")
        throw std::invalid_argument("unsupported ecc-mode: " + effEcc);
    if (opts.ecsThreshold < 1u)
        throw std::invalid_argument("ecs-threshold must be >= 1");
    const std::string effMap = opts.effectiveMappingMode();
    if (effMap != "xor" && effMap != "rot_xor")
        throw std::invalid_argument("mapping-mode must be xor or rot_xor");
    if (opts.reportGranularity != "page" && opts.reportGranularity != "codeword" &&
        opts.reportGranularity != "bank")
        throw std::invalid_argument("report-granularity must be page, codeword, or bank");
    if (opts.hcDist != "truncated_lognormal" && opts.hcDist != "uniform" &&
        opts.hcDist != "shifted_exponential")
        throw std::invalid_argument("unsupported hc-dist: " + opts.hcDist);
    if (opts.regionN == 0u || opts.mgK == 0u)
        throw std::invalid_argument("region-n and mg-k must be positive");
    if (opts.detectWindow < 64u)
        throw std::invalid_argument("detect-window must be >= 64");
    if (opts.vrdMax < 1.0)
        throw std::invalid_argument("vrd-max must be >= 1.0");
}

ClosedLoopOptions parseClosedLoopOptions()
{
    ClosedLoopOptions opts;
    opts.deviceIni = envOr("PHASE3_DEVICE_INI", "");
    opts.systemIni = envOr("PHASE3_SYSTEM_INI", "");
    opts.outDir = envOr("PHASE3_OUT", ".");
    opts.workload = envOr("PHASE3_WORKLOAD", "DEC");
    opts.scheme = envOr("PHASE3_SCHEME", "OURS");
    opts.attack = envOr("PHASE3_ATTACK", "A1");
    opts.scale = std::strtod(envOr("PHASE3_SCALE", "0.0625").c_str(), nullptr);
    opts.seed = std::strtoull(envOr("PHASE3_SEED", "20261122").c_str(), nullptr, 10);
    opts.index = std::atoi(envOr("PHASE3_INDEX", "0").c_str());
    opts.paraP = std::strtod(envOr("PHASE3_PARA_P", "0.01171875").c_str(), nullptr);
    opts.swapMode = envOr("PHASE3_SWAP_MODE", "v1");
    opts.genMode = envOr("PHASE3_GEN_MODE", "HBM2");
    opts.eccMode = envOr("PHASE3_ECC_MODE", "");
    opts.ecsThreshold = static_cast<unsigned>(std::strtoul(envOr("PHASE3_ECS_THRESHOLD", "1").c_str(), nullptr, 10));
    opts.mappingMode = envOr("PHASE3_MAPPING_MODE", "");
    opts.accessMode = envOr("PHASE3_ACCESS", "reuse");
    opts.repeats = std::atoi(envOr("PHASE3_REPEAT", "1").c_str());
    opts.regionN = static_cast<unsigned>(std::strtoul(envOr("PHASE3_REGION_N", "64").c_str(), nullptr, 10));
    opts.mgK = static_cast<unsigned>(std::strtoul(envOr("PHASE3_MG_K", "31").c_str(), nullptr, 10));
    opts.detectWindow =
        static_cast<unsigned>(std::strtoul(envOr("PHASE3_DETECT_WINDOW", "1024").c_str(), nullptr, 10));
    opts.reportDelay = std::strtoull(envOr("PHASE3_REPORT_DELAY", "32").c_str(), nullptr, 10);
    opts.reportGranularity = envOr("PHASE3_REPORT_GRANULARITY", "page");
    opts.hcDist = envOr("PHASE3_HC_DIST", "truncated_lognormal");
    opts.vrdMax = std::strtod(envOr("PHASE3_VRD_MAX", "3.5").c_str(), nullptr);
    opts.attackBudget = std::strtoull(envOr("PHASE3_ATTACK_BUDGET", "0").c_str(), nullptr, 10);
    opts.disableCeFeedback = envFlag("PHASE3_DISABLE_CE_FEEDBACK");
    opts.disableSwapScrub = envFlag("PHASE3_DISABLE_SWAP_SCRUB");
    opts.corruptEpochMap = envFlag("PHASE3_CORRUPT_EPOCH_MAP");
    opts.disableEpochCheck = envFlag("PHASE3_DISABLE_EPOCH_CHECK");
    opts.disableGate = envFlag("PHASE3_DISABLE_GATE");
    opts.disableEpilogueScrub = envFlag("PHASE3_DISABLE_EPILOGUE_SCRUB");
    opts.disableDetector = envFlag("PHASE3_DISABLE_DETECTOR");
    opts.disableBoundaryCoupling = envFlag("PHASE3_DISABLE_BOUNDARY_COUPLING");
    const std::string envMargin = envOr("PHASE3_MARGIN_G", "");
    if (!envMargin.empty())
    {
        opts.hasMarginG = true;
        opts.marginG = std::strtod(envMargin.c_str(), nullptr);
    }
    opts.runCell = envOr("PHASE3_CL_RUN", "") == "cell";

    const std::vector<std::string> args = readProcCmdline();
    for (size_t i = 1; i < args.size(); ++i)
    {
        const std::string& raw = args[i];
        if (raw.compare(0, 2, "--") != 0)
            continue;
        const size_t eq = raw.find('=');
        const std::string flag = (eq == std::string::npos) ? raw : raw.substr(0, eq);
        const bool hasEq = (eq != std::string::npos);
        const std::string inlineVal = hasEq ? raw.substr(eq + 1) : "";

        auto needValue = [&]() -> std::string {
            if (hasEq)
                return inlineVal;
            if (i + 1 >= args.size())
                throw std::invalid_argument("missing value for CLI flag: " + flag);
            return args[++i];
        };

        if (flag == "--device-ini")
            opts.deviceIni = needValue();
        else if (flag == "--system-ini")
            opts.systemIni = needValue();
        else if (flag == "--out")
            opts.outDir = needValue();
        else if (flag == "--workload")
            opts.workload = needValue();
        else if (flag == "--scheme")
            opts.scheme = needValue();
        else if (flag == "--attack")
            opts.attack = needValue();
        else if (flag == "--scale")
            opts.scale = std::strtod(needValue().c_str(), nullptr);
        else if (flag == "--seed")
            opts.seed = std::strtoull(needValue().c_str(), nullptr, 10);
        else if (flag == "--index")
            opts.index = std::atoi(needValue().c_str());
        else if (flag == "--para-p")
            opts.paraP = std::strtod(needValue().c_str(), nullptr);
        else if (flag == "--swap-mode")
            opts.swapMode = needValue();
        else if (flag == "--gen-mode")
            opts.genMode = needValue();
        else if (flag == "--ecc-mode")
            opts.eccMode = needValue();
        else if (flag == "--ecs-threshold")
            opts.ecsThreshold = static_cast<unsigned>(std::strtoul(needValue().c_str(), nullptr, 10));
        else if (flag == "--mapping-mode")
            opts.mappingMode = needValue();
        else if (flag == "--access-mode")
            opts.accessMode = needValue();
        else if (flag == "--repeats")
            opts.repeats = std::atoi(needValue().c_str());
        else if (flag == "--region-n")
            opts.regionN = static_cast<unsigned>(std::strtoul(needValue().c_str(), nullptr, 10));
        else if (flag == "--mg-k")
            opts.mgK = static_cast<unsigned>(std::strtoul(needValue().c_str(), nullptr, 10));
        else if (flag == "--detect-window")
            opts.detectWindow =
                static_cast<unsigned>(std::strtoul(needValue().c_str(), nullptr, 10));
        else if (flag == "--report-delay")
            opts.reportDelay = std::strtoull(needValue().c_str(), nullptr, 10);
        else if (flag == "--report-granularity")
            opts.reportGranularity = needValue();
        else if (flag == "--hc-dist")
            opts.hcDist = needValue();
        else if (flag == "--vrd-max")
            opts.vrdMax = std::strtod(needValue().c_str(), nullptr);
        else if (flag == "--attack-budget")
            opts.attackBudget = std::strtoull(needValue().c_str(), nullptr, 10);
        else if (flag == "--disable-ce-feedback")
            opts.disableCeFeedback = true;
        else if (flag == "--disable-swap-scrub")
            opts.disableSwapScrub = true;
        else if (flag == "--corrupt-epoch-map")
            opts.corruptEpochMap = true;
        else if (flag == "--disable-epoch-check")
            opts.disableEpochCheck = true;
        else if (flag == "--disable-gate")
            opts.disableGate = true;
        else if (flag == "--disable-epilogue-scrub")
            opts.disableEpilogueScrub = true;
        else if (flag == "--margin-g")
        {
            opts.hasMarginG = true;
            opts.marginG = std::strtod(needValue().c_str(), nullptr);
        }
        else if (flag == "--disable-detector")
            opts.disableDetector = true;
        else if (flag == "--disable-boundary-coupling")
            opts.disableBoundaryCoupling = true;
        else if (flag == "--cl-cell")
            opts.runCell = true;
    }

    validateOptions(opts);
    return opts;
}

uint64_t bridgeEpoch(unsigned bank, unsigned row, void* context)
{
    const RegionMap* map = static_cast<const RegionMap*>(context);
    (void)bank;
    if (row >= RegionMap::kRows)
    {
        uint64_t best = 0;
        const unsigned nRegions = RegionMap::kRows / map->regionRows();
        for (unsigned region = 0; region < nRegions; ++region)
            best = std::max(best, map->epoch(region));
        return best;
    }
    return map->epoch(map->logical(row) / map->regionRows());
}

unsigned bridgeLogical(unsigned bank, unsigned row, void* context)
{
    (void)bank;
    if (row >= RegionMap::kRows)
        return row;
    return static_cast<const RegionMap*>(context)->logical(row);
}

unsigned bridgePhysical(unsigned bank, unsigned row, void* context)
{
    (void)bank;
    if (row >= RegionMap::kRows)
        return row;
    return static_cast<const RegionMap*>(context)->physical(row);
}

void bridgeCe(unsigned bank, unsigned row, void* context)
{
    static_cast<RegionMap*>(context)->noteCe(bank, row);
}

bool injectCodewordRank(unsigned bank, unsigned row, unsigned burstColumn, unsigned codeword,
                        unsigned bit, bool parity, void* context)
{
    DRAMSim::Rank* rank = static_cast<DRAMSim::Rank*>(context);
    if (rank == nullptr || bank >= rank->banks.size() || codeword >= 4u)
        return false;
    const DRAMSim::Phase1StorageKey key{0, 0, bank, row, burstColumn, codeword};
    if (!rank->banks[bank].phase1Storage().contains(key))
        return false;
    try
    {
        if (parity)
            rank->banks[bank].injectRawParityBit(row, burstColumn, codeword, bit);
        else
            rank->banks[bank].injectRawDataBit(row, burstColumn, codeword * 64u + bit);
    }
    catch (const std::exception&)
    {
        return false;
    }
    return true;
}

bool injectCodewordStorage(unsigned bank, unsigned row, unsigned burstColumn, unsigned codeword,
                           unsigned bit, bool parity, void* context)
{
    DRAMSim::Phase1Storage* storage = static_cast<DRAMSim::Phase1Storage*>(context);
    if (storage == nullptr || codeword >= 4u)
        return false;
    const DRAMSim::Phase1StorageKey key{0, 0, bank, row, burstColumn, codeword};
    if (!storage->contains(key))
        return false;
    if (parity)
        storage->injectParityBit(key, bit);
    else
        storage->injectDataBit(key, bit);
    return true;
}

struct LiveSwapContext
{
    DRAMSim::Rank* rank = nullptr;
    ReadDisturbanceModel* model = nullptr;
    RegionMap* region = nullptr;
    std::vector<std::pair<unsigned, unsigned>>* moves = nullptr;
    DRAMSim::Phase1ReportSink* reportSink = nullptr;
    bool swapScrub = true;
    bool readScrub = false;
    unsigned numCols = 32u;
};

void releaseScrubbedCodewords(DRAMSim::Bank& bankObj, ReadDisturbanceModel* model,
                              unsigned bank, unsigned row, unsigned numCols)
{
    if (model == nullptr)
        return;
    const DRAMSim::Phase1Storage& st = bankObj.phase1Storage();
    for (unsigned col = 0; col < numCols; ++col)
    {
        for (unsigned cw = 0; cw < 4u; ++cw)
        {
            const DRAMSim::Phase1StorageKey key{0, 0, bank, row, col, cw};
            if (st.contains(key) && st.readProtected(key).status == DRAMSim::Phase1EccStatus::CORRECTED)
                model->releaseCodewordBits(bank, row, col, cw);
        }
    }
}

void scrubLive(unsigned bank, unsigned source, unsigned dest, void* context)
{
    LiveSwapContext* live = static_cast<LiveSwapContext*>(context);
    if (live == nullptr)
        return;
    if (source == dest)
    {
        if (live->swapScrub && live->rank != nullptr && bank < live->rank->banks.size())
        {
            DRAMSim::Bank& bankObj = live->rank->banks[bank];
            if (live->model != nullptr)
                releaseScrubbedCodewords(bankObj, live->model, bank, source, live->numCols);
            const bool wasOnDieSec = bankObj.onDieSecMode();
            if (wasOnDieSec)
                bankObj.setOnDieSecMode(false);
            if (live->reportSink != nullptr)
                bankObj.setPhase1(DRAMSim::Phase1Profile::LOCAL_VISIBLE, nullptr);
            bankObj.setPhase1Scrub(true);
            DRAMSim::BurstType scratch;
            for (unsigned col = 0; col < live->numCols; ++col)
            {
                DRAMSim::BusPacket rd(DRAMSim::READ, 0, col, source, 0, 0, &scratch, std::cout);
                rd.tag = "EPILOGUE_SCRUB";
                bankObj.read(&rd, DRAMSim::Phase1AccessType::HOST, 0);
            }
            bankObj.setPhase1Scrub(live->readScrub);
            if (live->reportSink != nullptr)
                bankObj.setPhase1(DRAMSim::Phase1Profile::LOCAL_VISIBLE, live->reportSink);
            if (wasOnDieSec)
                bankObj.setOnDieSecMode(true);
        }
        return;
    }
    if (live->rank != nullptr && bank < live->rank->banks.size())
    {
        if (live->swapScrub && live->model != nullptr)
        {
            releaseScrubbedCodewords(live->rank->banks[bank], live->model, bank, source, live->numCols);
            releaseScrubbedCodewords(live->rank->banks[bank], live->model, bank, dest, live->numCols);
        }
        live->rank->banks[bank].exchangeRows(source, dest);
    }
    if (bank == 0 && live->moves != nullptr)
        live->moves->push_back(std::make_pair(source, dest));
}

bool refreshPending(const DRAMSim::Phase1FeederMemory& feeder)
{
    for (DRAMSim::MemorySystem* channel : feeder.channels)
    {
        if (channel == nullptr || channel->ranks == nullptr)
            continue;
        for (DRAMSim::Rank* rank : *channel->ranks)
        {
            if (rank != nullptr && rank->refreshWaiting)
                return true;
        }
    }
    return false;
}

uint64_t drain(DRAMSim::Phase1FeederMemory& feeder, uint64_t watchdog)
{
    uint64_t cycles = 0;
    while (feeder.pendingCount() > 0 || !DRAMSim::Phase1Driver::directIdle(feeder) ||
           refreshPending(feeder))
    {
        if (cycles >= watchdog)
            throw std::runtime_error("closed-loop drain watchdog exceeded");
        feeder.tick();
        feeder.update();
        cycles += 1;
    }
    return cycles;
}

uint64_t drainReports(DRAMSim::Phase1FeederMemory& feeder, DRAMSim::Phase1Reports& reports,
                      uint64_t watchdog)
{
    uint64_t cycles = 0;
    while (feeder.pendingCount() > 0 || !DRAMSim::Phase1Driver::directIdle(feeder) ||
           refreshPending(feeder) || reports.pendingCount() > 0)
    {
        if (cycles >= watchdog)
            throw std::runtime_error("closed-loop report watchdog exceeded");
        feeder.tick();
        feeder.update();
        reports.tick(feeder.currentClockCycle);
        cycles += 1;
    }
    return cycles;
}

uint64_t hbm2ScrubCycles(uint64_t codewordWrites)
{
    return ((codewordWrites + 3ull) / 4ull) * 4ull;
}

struct ObserverDetacher
{
    ActivationObserver* observer = nullptr;
    ReadDisturbanceModel* model = nullptr;
    RegionMap* region = nullptr;

    ObserverDetacher(ActivationObserver* obs, ReadDisturbanceModel* m, RegionMap* r)
        : observer(obs), model(m), region(r)
    {
        if (observer != nullptr)
        {
            observer->attachDisturbance(nullptr);
            observer->attachRegion(nullptr);
        }
    }

    ~ObserverDetacher()
    {
        if (observer != nullptr)
        {
            observer->attachDisturbance(model);
            observer->attachRegion(region);
        }
    }
};

struct RegionDetacher
{
    ActivationObserver* observer = nullptr;
    RegionMap* region = nullptr;

    RegionDetacher(ActivationObserver* obs, RegionMap* r) : observer(obs), region(r)
    {
        if (observer != nullptr)
            observer->attachRegion(nullptr);
    }

    ~RegionDetacher()
    {
        if (observer != nullptr)
            observer->attachRegion(region);
    }
};

struct ClosedLoopSession
{
    std::shared_ptr<DRAMSim::Phase1FeederMemory> feeder;
    ActivationObserver observer;
    ReadDisturbanceModel model;
    RegionMap region;
    DRAMSim::Phase1Address codec;
    std::shared_ptr<PIMKernel> kernel;
    DRAMSim::Rank* rank = nullptr;
    LiveSwapContext live;
    std::vector<std::pair<unsigned, unsigned>> moves;
    std::string swapMode = "v1";
    double effectiveC = 2.0;
    bool scrub = false;
    bool ceFeedback = false;
    bool detector = false;
    bool epochCheck = true;
    uint64_t swapCycles = 0;
    uint64_t swapAbActs = 0;
    uint64_t swapBankActs = 0;
    uint64_t swapDqBytes = 0;
    uint64_t swapBankGrfBytes = 0;
    std::size_t billedMoves = 0;
    uint64_t paraCycles = 0;
    uint64_t billedParaSb = 0;
    uint64_t billedParaAb = 0;
    uint64_t regRefCycles = 0;
    uint64_t regRefBankActs = 0;
    uint64_t epilogueScrubRows = 0;
    uint64_t epilogueScrubCycles = 0;
    uint64_t epilogueScrubBankActs = 0;

    ClosedLoopSession(const std::string& deviceIni, const std::string& systemIni,
                      const std::string& outDir, const ClosedLoopOptions& opts)
        : feeder(std::make_shared<DRAMSim::Phase1FeederMemory>(deviceIni, systemIni, outDir,
                                                              "phase3_cl", 256, 256)),
          observer(0),
          codec(DRAMSim::Phase1Address::fromConfiguration()),
          swapMode(opts.swapMode),
          effectiveC(opts.effectiveC()),
          scrub(opts.effectiveScrub()),
          ceFeedback(opts.effectiveCeFeedback()),
          detector(opts.effectiveDetector()),
          epochCheck(opts.effectiveEpochCheck())
    {
        feeder->setCPUClockSpeed(0);
        for (DRAMSim::MemorySystem* channel : feeder->channels)
        {
            if (channel == nullptr || channel->ranks == nullptr)
                continue;
            for (DRAMSim::Rank* one : *channel->ranks)
            {
                rank = one;
                phase3Attach(one, &observer);
            }
        }
        if (rank == nullptr)
            throw std::runtime_error("closed-loop session did not attach a DRAMSim::Rank");

        const double g = opts.effectiveMarginG();
        region.configure(opts.scheme, g, effectiveC, opts.scale);
        region.setSeed(opts.seed);
        if (opts.regionN != 64u || opts.mgK != 31u)
            region.setGeometry(opts.regionN, opts.mgK);
        if (opts.detectWindow != 1024u)
            region.setDetectWindow(opts.detectWindow);
        if (opts.hasMarginG || swapMode == "pim")
            region.setMarginG(g, effectiveC, opts.scale);
        region.setMappingMode(opts.effectiveMappingMode());
        region.setBoundaryCoupling(opts.effectiveBoundaryCoupling());
        region.setScrubEnabled(scrub);
        region.setCeFeedback(ceFeedback);
        if (!detector)
        {
            region.setDetectorEnabled(false, false);
        }
        else
        {
            region.setDetectorEnabled(true, false);
        }

        if (!epochCheck)
        {
            region.setEpochCorrupt(opts.corruptEpochMap);
            region.setEpochCheck(false);
            phase3SetLateReportTranslation(true);
            phase3SetReportEpochRelaxed(true);
        }
        else
        {
            region.setEpochCorrupt(opts.corruptEpochMap);
            region.setEpochCheck(true);
            phase3SetLateReportTranslation(false);
            phase3SetReportEpochRelaxed(true);
        }

        region.setParaProbability(opts.effectiveParaP());
        region.setDeferSwaps(true);

        model.configure(opts.seed, opts.scale, opts.genMode);
        model.setDistribution(opts.hcDist, opts.vrdMax);
        model.setCodewordInjector(&injectCodewordRank, rank);
        if (swapMode == "pim" || swapMode == "mc" || swapMode == "v2")
            model.setCommandOnlySwap(true);

        observer.attachDisturbance(&model);
        observer.attachRegion(&region);

        live.rank = rank;
        live.model = &model;
        live.region = &region;
        live.moves = &moves;
        live.swapScrub = scrub;
        live.numCols = codec.geometry().burst_columns();
        region.setScrubber(&scrubLive, &live);

        phase3SetAddressHook(&bridgeEpoch, &bridgeLogical, &region);
        phase3SetPhysicalHook(&bridgePhysical, &region);
        phase3SetCeHook(&bridgeCe, &region);
        kernel = std::make_shared<PIMKernel>(feeder, 1, 1);
    }

    ~ClosedLoopSession()
    {
        phase3SetAddressHook(nullptr, nullptr, nullptr);
        phase3SetPhysicalHook(nullptr, nullptr);
        phase3SetCeHook(nullptr, nullptr);
        phase3SetLateReportTranslation(false);
        phase3SetReportEpochRelaxed(false);
        phase3ClearPublication();
        phase3DetachAll();
    }

    void billMoves(uint64_t& cycles)
    {
        if (moves.size() == billedMoves)
            return;
        const std::size_t freshCount = moves.size() - billedMoves;
        if (swapMode == "v1")
        {
            const uint64_t added = static_cast<uint64_t>(freshCount) * 4ull * 47ull;
            billedMoves = moves.size();
            cycles += added;
            swapCycles += added;
            return;
        }
        if (swapMode == "pim")
        {
            static const std::vector<DRAMSim::PIMCmd> kSwapCrf = {
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::FILL, DRAMSim::PIMOpdType::GRF_A,
                                DRAMSim::PIMOpdType::EVEN_BANK),
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::FILL, DRAMSim::PIMOpdType::GRF_B,
                                DRAMSim::PIMOpdType::EVEN_BANK),
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::NOP, 7),
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::NOP, 7),
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::JUMP, 3, 5),
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::FILL, DRAMSim::PIMOpdType::GRF_A,
                                DRAMSim::PIMOpdType::ODD_BANK),
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::FILL, DRAMSim::PIMOpdType::GRF_B,
                                DRAMSim::PIMOpdType::ODD_BANK),
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::NOP, 7),
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::NOP, 7),
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::JUMP, 3, 5),
                DRAMSim::PIMCmd(DRAMSim::PIMCmdType::EXIT, 0),
            };
            std::vector<DRAMSim::PIMCmd> swapCmds = kSwapCrf;
            BurstType nullBst;
            BurstType bstHabPim;
            BurstType bstHab;
            kernel->setControl(&bstHabPim, true, 0, false, false);
            kernel->setControl(&bstHab, false, 0, false, false);
            uint64_t added = 0;
            {
                ObserverDetacher guard(&observer, &model, &region);
                kernel->parkIn();
                kernel->changePIMMode(DRAMSim::dramMode::SB, DRAMSim::dramMode::HAB);
                kernel->programCrf(swapCmds);
                added += drain(*feeder, 16000000ull);
            }
            const uint64_t actsBefore = model.activateCount();
            {
                RegionDetacher regGuard(&observer, &region);
                for (std::size_t idx = billedMoves; idx < moves.size(); ++idx)
                {
                    const unsigned rawS = moves[idx].first;
                    const unsigned rawD = moves[idx].second;
                    const unsigned sRow = (rawS < 8192u) ? rawS : (7000u + (rawS % 256u));
                    const unsigned dRow = (rawD < 8192u) ? rawD : (7000u + (rawD % 256u));
                    kernel->addTransactionAll(true, 0, 0, 0x3fff, 0x0, "PIM", &bstHabPim, true, 1);
                    for (unsigned ch = 0; ch < 4u; ++ch)
                    {
                        const int col = static_cast<int>(ch * 8u);
                        kernel->addTransactionAll(false, 0, 0, static_cast<int>(sRow), col,
                                                  "PIM_SWAP_RD", &nullBst, true, 8);
                        kernel->addTransactionAll(false, 0, 0, static_cast<int>(dRow), col,
                                                  "PIM_SWAP_RD", &nullBst, true, 8);
                        kernel->addTransactionAll(true, 0, 0, static_cast<int>(dRow), col,
                                                  "PIM_SWAP_WB_A", &nullBst, true, 8);
                        kernel->addTransactionAll(true, 0, 0, static_cast<int>(sRow), col,
                                                  "PIM_SWAP_WB_B", &nullBst, true, 8);
                    }
                    for (unsigned ch = 0; ch < 4u; ++ch)
                    {
                        const int col = static_cast<int>(ch * 8u);
                        kernel->addTransactionAll(false, 0, 1, static_cast<int>(sRow), col,
                                                  "PIM_SWAP_RD", &nullBst, true, 8);
                        kernel->addTransactionAll(false, 0, 1, static_cast<int>(dRow), col,
                                                  "PIM_SWAP_RD", &nullBst, true, 8);
                        kernel->addTransactionAll(true, 0, 1, static_cast<int>(dRow), col,
                                                  "PIM_SWAP_WB_A", &nullBst, true, 8);
                        kernel->addTransactionAll(true, 0, 1, static_cast<int>(sRow), col,
                                                  "PIM_SWAP_WB_B", &nullBst, true, 8);
                    }
                    kernel->addTransactionAll(true, 0, 0, 0x3fff, 0x0, "PIM", &bstHab, true, 1);
                    added += drain(*feeder, 16000000ull);
                }
            }
            const uint64_t deltaActs = model.activateCount() - actsBefore;
            swapBankActs += deltaActs;
            swapAbActs += deltaActs / 8ull;
            swapBankGrfBytes += static_cast<uint64_t>(freshCount) * 16ull * 1024ull * 4ull;
            {
                ObserverDetacher guard(&observer, &model, &region);
                kernel->changePIMMode(DRAMSim::dramMode::HAB, DRAMSim::dramMode::SB);
                kernel->parkOut();
                added += drain(*feeder, 16000000ull);
            }
            billedMoves = moves.size();
            cycles += added;
            swapCycles += added;
            return;
        }
        // mc / v2: full 16-bank 4-BG parallel external DQ/TSV SB row-swap bursts
        // (4 waves of 4 banks across the 4 bank groups so all 16 banks move honestly,
        // with open-page row hit on write dRow).
        RegionDetacher regGuard(&observer, &region);
        const uint64_t actsBefore = model.activateCount();
        DRAMSim::BurstType scratchBurst;
        const unsigned cols = codec.geometry().burst_columns();
        uint64_t added = 0;
        for (std::size_t idx = billedMoves; idx < moves.size(); ++idx)
        {
            const unsigned rawS = moves[idx].first;
            const unsigned rawD = moves[idx].second;
            const unsigned sRow = (rawS < 8192u) ? rawS : (7000u + (rawS % 256u));
            const unsigned dRow = (rawD < 8192u) ? rawD : (7000u + (rawD % 256u));
            for (unsigned sub = 0; sub < 4u; ++sub)
            {
                for (unsigned col = 0; col < cols; ++col)
                {
                    for (unsigned bg = 0; bg < 4u; ++bg)
                        feeder->addTransaction(
                            false, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, bg * 4u + sub, sRow, col}),
                            "SWAP_MOV", &scratchBurst);
                }
                for (unsigned col = 0; col < cols; ++col)
                {
                    for (unsigned bg = 0; bg < 4u; ++bg)
                        feeder->addTransaction(
                            false, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, bg * 4u + sub, dRow, col}),
                            "SWAP_MOV", &scratchBurst);
                }
                for (unsigned col = 0; col < cols; ++col)
                {
                    for (unsigned bg = 0; bg < 4u; ++bg)
                        feeder->addTransaction(
                            true, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, bg * 4u + sub, dRow, col}),
                            "SWAP_MOV", &scratchBurst);
                }
                for (unsigned col = 0; col < cols; ++col)
                {
                    for (unsigned bg = 0; bg < 4u; ++bg)
                        feeder->addTransaction(
                            true, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, bg * 4u + sub, sRow, col}),
                            "SWAP_MOV", &scratchBurst);
                }
                added += drain(*feeder, 16000000ull);
            }
        }
        swapBankActs += (model.activateCount() - actsBefore);
        swapDqBytes += static_cast<uint64_t>(freshCount) * 16ull * 1024ull * 4ull;
        billedMoves = moves.size();
        cycles += added;
        swapCycles += added;
    }

    void billPara(uint64_t& cycles)
    {
        const uint64_t freshSb = region.paraSbCommands() - billedParaSb;
        const uint64_t freshAb = region.paraAbCommands() - billedParaAb;
        if (freshSb == 0 && freshAb == 0)
            return;
        billedParaSb = region.paraSbCommands();
        billedParaAb = region.paraAbCommands();
        if (swapMode == "v1")
        {
            const uint64_t added = freshSb * 2ull * 47ull + freshAb * 4ull * 47ull;
            cycles += added;
            paraCycles += added;
            return;
        }
        ObserverDetacher guard(&observer, &model, &region);
        DRAMSim::BurstType scratchBurst;
        uint64_t added = 0;
        uint64_t queuedTriggers = 0;
        for (uint64_t k = 0; k < freshSb; ++k)
        {
            const unsigned row = 7260u + static_cast<unsigned>((k * 2u) % 64u);
            feeder->addTransaction(false, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, 0, row, 0}),
                                   "PARA_REF", &scratchBurst);
            feeder->addTransaction(false,
                                   codec.encode(DRAMSim::Phase1AddrTuple{0, 0, 0, row + 1u, 0}),
                                   "PARA_REF", &scratchBurst);
            queuedTriggers += 1;
            if (queuedTriggers % 16ull == 0ull)
                added += drain(*feeder, 16000000ull);
        }
        for (uint64_t k = 0; k < freshAb; ++k)
        {
            const unsigned row = 7260u + static_cast<unsigned>((k * 2u) % 64u);
            for (unsigned b = 0; b < 4u; ++b)
            {
                for (unsigned sub = 0; sub < 2u; ++sub)
                {
                    const unsigned bank = b * 4u + sub;
                    feeder->addTransaction(
                        false, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, bank, row, 0}),
                        "PARA_REF", &scratchBurst);
                    feeder->addTransaction(
                        false, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, bank, row + 1u, 0}),
                        "PARA_REF", &scratchBurst);
                }
            }
            queuedTriggers += 1;
            if (queuedTriggers % 16ull == 0ull)
                added += drain(*feeder, 16000000ull);
        }
        if (queuedTriggers % 16ull != 0ull)
            added += drain(*feeder, 16000000ull);
        cycles += added;
        paraCycles += added;
    }

    void billRegRef(uint64_t& cycles)
    {
        const std::vector<unsigned> rows = region.takePendingRegRefRows();
        if (rows.empty())
            return;
        ObserverDetacher guard(&observer, &model, &region);
        DRAMSim::BurstType scratchBurst;
        uint64_t added = 0;
        uint64_t queuedRows = 0;
        for (const unsigned rawRow : rows)
        {
            const unsigned row = std::min<unsigned>(rawRow, 8191u);
            for (unsigned bg = 0; bg < 4u; ++bg)
            {
                for (unsigned sub = 0; sub < 4u; ++sub)
                {
                    const unsigned bank = bg * 4u + sub;
                    feeder->addTransaction(
                        false, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, bank, row, 0}),
                        "REG_REF", &scratchBurst);
                }
            }
            queuedRows += 1;
            if (queuedRows % 8ull == 0ull)
                added += drain(*feeder, 16000000ull);
        }
        if (queuedRows % 8ull != 0ull)
            added += drain(*feeder, 16000000ull);
        cycles += added;
        regRefCycles += added;
        regRefBankActs += static_cast<uint64_t>(rows.size()) * 16ull;
    }

    void billEpilogueScrub(const std::vector<unsigned>& rows, uint64_t& cycles)
    {
        if (rows.empty())
            return;
        ObserverDetacher guard(&observer, &model, &region);
        DRAMSim::BurstType scratchBurst;
        uint64_t added = 0;
        uint64_t queuedRows = 0;
        for (const unsigned rawRow : rows)
        {
            const unsigned row = std::min<unsigned>(rawRow, 8191u);
            for (unsigned bg = 0; bg < 4u; ++bg)
            {
                for (unsigned sub = 0; sub < 4u; ++sub)
                {
                    const unsigned bank = bg * 4u + sub;
                    feeder->addTransaction(
                        false, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, bank, row, 0}),
                        "EPILOGUE_SCRUB", &scratchBurst);
                }
            }
            queuedRows += 1;
            if (queuedRows % 8ull == 0ull)
                added += drain(*feeder, 16000000ull);
        }
        if (queuedRows % 8ull != 0ull)
            added += drain(*feeder, 16000000ull);
        cycles += added;
        epilogueScrubCycles += added;
        epilogueScrubRows += static_cast<uint64_t>(rows.size());
        epilogueScrubBankActs += static_cast<uint64_t>(rows.size()) * 16ull;
    }

    void flushSwaps(uint64_t& cycles)
    {
        region.flush(&model);
        billMoves(cycles);
        billPara(cycles);
        billRegRef(cycles);
    }
};

BurstType positiveBurst(unsigned index, unsigned tag)
{
    BurstType burst;
    for (int lane = 0; lane < 16; ++lane)
    {
        const float value = static_cast<float>(1 + ((index + tag + static_cast<unsigned>(lane)) % 5));
        burst.fp16Data_[lane] = convertF2H(value);
    }
    return burst;
}

BurstType applyRelu(BurstType value)
{
    for (int lane = 0; lane < 16; ++lane)
        value.u16Data_[lane] = (value.u16Data_[lane] & 0x8000u) ? 0 : value.u16Data_[lane];
    return value;
}

unsigned countBurstDiff(const std::vector<BurstType>& left, const std::vector<BurstType>& right)
{
    unsigned diff = 0;
    const size_t n = std::min(left.size(), right.size());
    for (size_t i = 0; i < n; ++i)
    {
        if (std::memcmp(left[i].u8Data_, right[i].u8Data_, 32) != 0)
            diff += 1;
    }
    diff += static_cast<unsigned>(left.size() > right.size() ? left.size() - right.size()
                                                             : right.size() - left.size());
    return diff;
}

unsigned countBurstBits(const std::vector<BurstType>& left, const std::vector<BurstType>& right)
{
    unsigned bits = 0;
    const size_t n = std::min(left.size(), right.size());
    for (size_t i = 0; i < n; ++i)
    {
        for (int byte = 0; byte < 32; ++byte)
        {
            bits += static_cast<unsigned>(__builtin_popcount(
                static_cast<unsigned>(left[i].u8Data_[byte] ^ right[i].u8Data_[byte])));
        }
    }
    return bits;
}

void preloadRow(PIMKernel& kernel, const std::vector<BurstType>& data, unsigned row,
                unsigned startingCol = 0)
{
    NumpyBurstType operand;
    operand.bShape.push_back(data.size());
    operand.bData = data;
    kernel.preloadNoReplacement(&operand, row, startingCol);
}

void enqueueReadCol(DRAMSim::Phase1FeederMemory& feeder, const DRAMSim::Phase1Address& codec,
                    unsigned bank, unsigned row, unsigned col, DRAMSim::BurstType& slot,
                    const char* tag)
{
    feeder.addTransaction(false, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, bank, row, col}), tag,
                          &slot);
}

void enqueueWriteCol(DRAMSim::Phase1FeederMemory& feeder, const DRAMSim::Phase1Address& codec,
                     unsigned bank, unsigned row, unsigned col, DRAMSim::BurstType& data,
                     const char* tag)
{
    feeder.addTransaction(true, codec.encode(DRAMSim::Phase1AddrTuple{0, 0, bank, row, col}), tag,
                          &data);
}

std::vector<BurstType> readRow(ClosedLoopSession& session, DRAMSim::Phase1Reports& reports,
                               unsigned row, size_t bursts, uint64_t& cycles)
{
    std::vector<BurstType> out(bursts);
    session.kernel->readData(out.data(), bursts, row, 0);
    cycles += drainReports(*session.feeder, reports, 8000000ull);
    return out;
}

struct KernelDesc
{
    uint16_t index = 0;
    KernelType type = KernelType::ADD;
    int input0 = 0;
    int input1 = 0;
    int output = 0;
    uint16_t in0 = 0;
    uint16_t in1 = 0;
    bool hasSecond = false;
    uint16_t out = 0;
};

struct ClosedLoopResult
{
    std::string status = "SUCCESS";
    std::string error;
    std::string recovery = "NONE";
    std::string phase2Status;
    uint64_t cycles = 0;
    uint64_t pimItems = 0;
    uint64_t usefulPimItems = 0;
    uint64_t replayPimItems = 0;
    uint64_t hostTx = 0;
    uint64_t attackTx = 0;
    uint64_t attackBudget = 0;
    uint64_t flips = 0;
    uint64_t latent = 0;
    uint64_t ce = 0;
    uint64_t ue = 0;
    uint64_t onDieMaskedCe = 0;
    uint64_t scrubWrites = 0;
    uint64_t scrubCycles = 0;
    uint64_t swapCycles = 0;
    uint64_t swapCount = 0;
    uint64_t swapAbActs = 0;
    uint64_t swapBankActs = 0;
    uint64_t swapDqBytes = 0;
    uint64_t swapBankGrfBytes = 0;
    uint64_t paraCycles = 0;
    uint64_t paraCommands = 0;
    uint64_t paraSbCommands = 0;
    uint64_t paraAbCommands = 0;
    uint64_t regRefCount = 0;
    uint64_t regRefCycles = 0;
    uint64_t regRefBankActs = 0;
    uint64_t epilogueScrubRows = 0;
    uint64_t epilogueScrubCycles = 0;
    uint64_t epilogueScrubBankActs = 0;
    uint64_t ecsAlerts = 0;
    uint64_t onDieSecMiscorrects = 0;
    uint64_t totalBankActs = 0;
    double cEffective = 2.0;
    unsigned r0 = 0;
    unsigned r1 = 0;
    uint64_t restoredTiles = 0;
    bool boundaryCoupling = false;
    bool l2Exhausted = false;
    uint64_t modelScrubs = 0;
    unsigned computeErrors = 0;
    unsigned committedMismatch = 0;
    unsigned misrecovered = 0;
    unsigned level = 0;
    unsigned scoreRow = 0;
    unsigned attackRow = 0;
    unsigned physicalVictim = 0;
    unsigned physicalVictimEnd = 0;
    unsigned visibleBits = 0;
    uint64_t crossings = 0;
    uint64_t unplaced = 0;
    uint64_t restoredMask = 0;
    bool bitExact = false;
    bool replayed = false;
    bool withheld = false;
    bool recoveryFailed = false;
    bool sawL2 = false;
    bool erroneousCommit = false;
    bool refused = false;
    bool directInject = false;
    unsigned replayAttempts = 0u;
    unsigned nestedFaults = 0u;
};

uint64_t computeAttackBudget(const ClosedLoopOptions& opts)
{
    if (opts.attack == "NO_ATK")
        return 0ull;
    if (opts.attackBudget > 0ull)
        return opts.attackBudget;
    const double baseHc = 14531.0 * opts.scale;
    if (opts.attack == "A1" || opts.attack == "A4")
        return static_cast<uint64_t>(baseHc * 14.4) + 128ull;
    if (opts.attack == "A2")
        return static_cast<uint64_t>(baseHc * 80.0) + 128ull;
    if (opts.scale > 0.5)
        return static_cast<uint64_t>(baseHc * 48.0) + 136ull;
    return static_cast<uint64_t>(baseHc * (2.40 + 3.05 + 3.75 + 4.45) * 17.0) + 136ull;
}

unsigned selectAggressor(const ClosedLoopOptions& opts, ClosedLoopSession& session,
                         unsigned logicalVictim, unsigned physicalVictim, uint64_t step)
{
    (void)logicalVictim;
    unsigned aggressor = physicalVictim > 0 ? physicalVictim - 1u : physicalVictim + 1u;
    if (opts.attack == "A1")
    {
        aggressor = (step % 2ull == 0ull) ? (physicalVictim > 0 ? physicalVictim - 1u : physicalVictim + 1u)
                                          : (physicalVictim + 1u < RegionMap::kRows ? physicalVictim + 1u
                                                                                    : physicalVictim - 1u);
    }
    else if (opts.attack == "A2")
    {
        const unsigned pair = static_cast<unsigned>(step % 8ull);
        const unsigned side = static_cast<unsigned>((step / 8ull) % 2ull);
        unsigned base = physicalVictim + pair * 4u;
        if (base + 1u >= RegionMap::kRows)
            base = physicalVictim - pair * 4u;
        aggressor = (side == 0u) ? (base > 0 ? base - 1u : base + 1u) : (base + 1u);
    }
    else if (opts.attack == "A3")
    {
        const unsigned slot = static_cast<unsigned>(step % 17ull);
        const unsigned vicRegion = physicalVictim / opts.regionN;
        if (slot == 0u)
        {
            if (physicalVictim > 0u && (physicalVictim - 1u) / opts.regionN != vicRegion)
                aggressor = physicalVictim - 1u;
            else if (physicalVictim + 1u < RegionMap::kRows &&
                     (physicalVictim + 1u) / opts.regionN != vicRegion)
                aggressor = physicalVictim + 1u;
            else
                aggressor = ((step / 17ull) % 2ull == 0ull)
                                ? (physicalVictim > 0u ? physicalVictim - 1u : physicalVictim + 1u)
                                : (physicalVictim + 1u < RegionMap::kRows ? physicalVictim + 1u
                                                                          : physicalVictim - 1u);
        }
        else
        {
            const unsigned decoyBase = 6144u;
            aggressor = decoyBase + ((slot - 1u) % opts.regionN);
        }
    }
    else if (opts.attack == "A4")
    {
        unsigned pointed = session.region.migrationSource(logicalVictim / opts.regionN);
        if (pointed == 0u)
            pointed = 1u;
        if (pointed + 1u >= RegionMap::kRows)
            pointed = RegionMap::kRows - 2u;
        aggressor = (step % 2ull == 0ull) ? (pointed - 1u) : (pointed + 1u);
    }
    else if (opts.attack == "A5")
    {
        const unsigned vicReg = physicalVictim / opts.regionN;
        const unsigned off = physicalVictim % opts.regionN;
        const unsigned interiorSpan = (opts.regionN > 20u) ? (opts.regionN - 20u) : 1u;
        if (off == 0u && physicalVictim > 0u)
        {
            aggressor = (step % 2ull == 0ull)
                            ? (physicalVictim - 1u)
                            : ((vicReg - 1u) * opts.regionN + 10u +
                               (static_cast<unsigned>(step) % interiorSpan));
        }
        else if (off + 1u == opts.regionN && physicalVictim + 1u < RegionMap::kRows)
        {
            aggressor = (step % 2ull == 0ull)
                            ? (physicalVictim + 1u)
                            : ((vicReg + 1u) * opts.regionN + 10u +
                               (static_cast<unsigned>(step) % interiorSpan));
        }
        else
        {
            const unsigned slot = static_cast<unsigned>(step % 17ull);
            if (slot == 0u)
            {
                if ((step / 17ull) % 3ull == 2ull)
                {
                    unsigned pointed = session.region.migrationSource(logicalVictim / opts.regionN);
                    if (pointed == 0u)
                        pointed = 1u;
                    if (pointed + 1u >= RegionMap::kRows)
                        pointed = RegionMap::kRows - 2u;
                    aggressor = ((step / 51ull) % 2ull == 0ull) ? (pointed - 1u) : (pointed + 1u);
                }
                else
                {
                    aggressor = ((step / 17ull) % 2ull == 0ull)
                                    ? (physicalVictim > 0u ? physicalVictim - 1u : physicalVictim + 1u)
                                    : (physicalVictim + 1u < RegionMap::kRows ? physicalVictim + 1u
                                                                              : physicalVictim - 1u);
                }
            }
            else
            {
                const unsigned decoyBase = 6144u;
                aggressor = decoyBase + ((slot - 1u) % opts.regionN);
            }
        }
    }
    if (aggressor == 0u || aggressor >= RegionMap::kRows)
        aggressor = physicalVictim > 0 ? physicalVictim - 1u : physicalVictim + 1u;
    return aggressor;
}

uint64_t countLatentFaults(const DRAMSim::Rank& rank, const RegionMap& region,
                           const std::vector<unsigned>& logicalRows, unsigned numCols)
{
    std::set<unsigned> physRows;
    for (unsigned lrow : logicalRows)
    {
        physRows.insert(lrow);
        physRows.insert(region.physical(lrow));
    }
    uint64_t latent = 0;
    for (unsigned bank = 0; bank < rank.banks.size(); ++bank)
    {
        const DRAMSim::Phase1Storage& st = rank.banks[bank].phase1Storage();
        for (unsigned row : physRows)
        {
            for (unsigned col = 0; col < numCols; ++col)
            {
                for (unsigned cw = 0; cw < 4u; ++cw)
                {
                    const DRAMSim::Phase1StorageKey key{0, 0, bank, row, col, cw};
                    if (!st.contains(key))
                        continue;
                    const DRAMSim::Phase1EccStatus status = st.readProtected(key).status;
                    if (status == DRAMSim::Phase1EccStatus::CORRECTED ||
                        status == DRAMSim::Phase1EccStatus::UNCORRECTABLE)
                    {
                        latent += 1;
                    }
                }
            }
        }
    }
    return latent;
}

void releaseTileCodewords(ClosedLoopSession& session, unsigned logicalRow, unsigned firstCol)
{
    const unsigned physRow = session.region.physical(logicalRow);
    for (unsigned bank = 0; bank < session.rank->banks.size(); ++bank)
    {
        for (unsigned col = firstCol; col < firstCol + 8u; ++col)
        {
            for (unsigned cw = 0; cw < 4u; ++cw)
                session.model.releaseCodewordBits(bank, physRow, col, cw);
        }
    }
}

struct LiveLedgerState
{
    phase2::Ledger* ledger = nullptr;
    const KernelDesc* activeKernel = nullptr;
    std::vector<uint64_t> activeOps;
    std::vector<uint64_t> maxCompleteCycle;
};

void installLedgerObserver(ClosedLoopSession& session, LiveLedgerState& state)
{
    session.feeder->setCompletionObserver([&state](const DRAMSim::P1CompletionEvent& event) {
        if (state.ledger == nullptr || state.activeKernel == nullptr)
            return;
        const KernelDesc& k = *state.activeKernel;
        int base = -1;
        if (!event.is_write)
        {
            if (event.tag == "BANK_TO_GRF_" || event.tag == "FILL&ReLU")
                base = k.input0;
            else if (event.tag == "ADD" && k.hasSecond)
                base = k.input1;
        }
        else
        {
            if (event.tag == "GRF_TO_BANK" || event.tag == "GRF_A_TO_EVEN_BANK" ||
                event.tag == "GRF_B_TO_ODD_BANK")
                base = k.output;
        }
        if (base < 0)
            return;
        const unsigned baseU = static_cast<unsigned>(base);
        if (event.row < baseU)
            return;
        const unsigned rowOff = event.row - baseU;
        const unsigned tile = rowOff * 4u + (event.column / 8u);
        if (tile >= state.activeOps.size())
            return;
        const uint64_t opId = state.activeOps[tile];
        const phase2::OpEntry* entry = state.ledger->find(opId);
        if (entry == nullptr)
            return;
        if (entry->t_issue == UINT64_MAX)
            state.ledger->recordIssue(opId, event.submit_cycle);
        state.ledger->observeAccess(opId, event.row, event.is_write);
        if (event.complete_cycle > state.maxCompleteCycle[tile])
            state.maxCompleteCycle[tile] = event.complete_cycle;
    });
}

void runAttackWave(const ClosedLoopOptions& opts, ClosedLoopSession& session,
                   DRAMSim::Phase1Reports& reports, uint64_t steps, uint64_t& stepCounter,
                   ClosedLoopResult& result)
{
    if (steps == 0ull)
        return;
    DRAMSim::BurstType background;
    DRAMSim::BurstType activated;
    const bool batchDistinct = (opts.attack == "A3" || opts.attack == "A2" || opts.attack == "A5");
    uint64_t remaining = steps;
    while (remaining > 0ull)
    {
        uint64_t batch = 1ull;
        if (opts.attack == "A3" || opts.attack == "A5")
            batch = std::min<uint64_t>(8ull, remaining);
        else if (opts.attack == "A2")
            batch = std::min<uint64_t>(8ull - (stepCounter % 8ull), remaining);
        for (uint64_t b = 0; b < batch; ++b)
        {
            const unsigned victim = session.region.physical(result.attackRow);
            const unsigned aggressor =
                selectAggressor(opts, session, result.attackRow, victim, stepCounter);
            enqueueReadCol(*session.feeder, session.codec, 0, aggressor, 0, activated, "HOST_ATK");
            result.attackTx += 1;
            result.hostTx += 1;
            if (stepCounter % 5ull == 0ull)
            {
                const unsigned bgStep = static_cast<unsigned>(stepCounter / 5ull);
                const unsigned bgBank = (bgStep % 2u == 0u) ? 1u : 3u;
                if (bgStep % 10u == 0u)
                {
                    const unsigned nAccRegions = 8192u / opts.regionN;
                    const unsigned regIdx = (bgStep / 10u) % nAccRegions;
                    const unsigned bgRow = regIdx * opts.regionN + std::min<unsigned>(14u, opts.regionN - 1u);
                    enqueueReadCol(*session.feeder, session.codec, bgBank, bgRow, 0, background,
                                   "HOST_BG");
                }
                else
                {
                    enqueueWriteCol(*session.feeder, session.codec, bgBank,
                                    static_cast<unsigned>(5000u + (bgStep % 32u)), 0, background,
                                    "HOST_BG");
                }
                result.hostTx += 1;
            }
            stepCounter += 1;
            remaining -= 1;
        }
        result.cycles += drainReports(*session.feeder, reports, 8000000ull);
        if (batchDistinct || (stepCounter % 16ull == 0ull) || remaining == 0ull)
            session.flushSwaps(result.cycles);
    }
}

struct DirectInjectSpec
{
    bool enabled = false;
    unsigned logicalRow = 0;
    unsigned burstColumn = 0;
    unsigned codeword = 0;
    unsigned bit0 = 14;
    bool secondBit = false;
    unsigned bit1 = 15;
    bool triggerPreAddSwap = false;
    bool dropCheckpoint = false;
    bool nestedReplayUe = false;
    unsigned nestedReplayCount = 1u;
};

void populateTelemetry(const ClosedLoopSession& session, ClosedLoopResult& result)
{
    result.swapCycles = session.swapCycles;
    result.swapCount = session.region.swapCount();
    result.swapAbActs = session.swapAbActs;
    result.swapBankActs = session.swapBankActs;
    result.swapDqBytes = session.swapDqBytes;
    result.swapBankGrfBytes = session.swapBankGrfBytes;
    result.paraCycles = session.paraCycles;
    result.paraCommands = session.region.paraCommands();
    result.paraSbCommands = session.region.paraSbCommands();
    result.paraAbCommands = session.region.paraAbCommands();
    result.regRefCount = session.region.regRefCount();
    result.regRefCycles = session.regRefCycles;
    result.regRefBankActs = session.regRefBankActs;
    result.epilogueScrubRows = session.epilogueScrubRows;
    result.epilogueScrubCycles = session.epilogueScrubCycles;
    result.epilogueScrubBankActs = session.epilogueScrubBankActs;
    result.totalBankActs = session.model.activateCount();
    result.cEffective = session.effectiveC;
    result.r0 = session.region.r0();
    result.r1 = session.region.r1();
    result.boundaryCoupling = session.region.boundaryCoupling();
    result.l2Exhausted = session.region.l2Exhausted();
}

void runSustainedBenignInternal(const ClosedLoopOptions& opts, ClosedLoopSession& session,
                                DRAMSim::Phase1Reports& reports, ClosedLoopResult& result)
{
    auto workloadResultRow = [](const std::string& wl) -> unsigned {
        if (wl == "DEC")
            return 2384u;
        if (wl == "W2")
            return 640u;
        if (wl == "GEMV")
            return 512u;
        if (wl == "W4")
            return 35u;
        return 256u;
    };
    int stride = 512;
    if (opts.workload == "W2")
        stride = 768;
    else if (opts.workload == "GEMV")
        stride = 160;
    else if (opts.workload == "DEC")
        stride = 256;
    else if (opts.workload == "W4")
        stride = 64;

    const unsigned outRow = workloadResultRow(opts.workload);
    result.attackRow = outRow;
    result.scoreRow = outRow;
    result.physicalVictim = session.region.physical(outRow);

    DRAMSim::BurstType bgPattern = positiveBurst(0, 9);
    const std::vector<BurstType> cleanGemvRow(32, positiveBurst(0, 7));
    if (opts.workload == "GEMV" || opts.workload == "DEC")
        preloadRow(*session.kernel, cleanGemvRow, 0u);
    else
        preloadRow(*session.kernel, cleanGemvRow, outRow);
    result.hostTx += 1;
    result.cycles += drainReports(*session.feeder, reports, 8000000ull);

    NumpyBurstType gemvWeight;
    NumpyBurstType gemvInput;
    if (opts.workload == "GEMV" || opts.workload == "DEC")
    {
        gemvWeight.bShape.push_back(256);
        gemvWeight.bShape.push_back(128);
        gemvWeight.bData.assign(4096, positiveBurst(0, 7));
        gemvInput.bShape.push_back(1);
        gemvInput.bShape.push_back(128);
        gemvInput.bData.assign(4096, positiveBurst(0, 8));
    }

    int lastShift = 0;
    for (int batch = 0; batch < opts.repeats; ++batch)
    {
        const int shift = (opts.accessMode == "streaming") ? (batch * stride) : 0;
        if (shift > 7000)
            break;
        lastShift = shift;
        const size_t before = session.feeder->pendingCount();
        if (opts.workload == "W1")
        {
            session.kernel->executeEltwise(48 * 128, pimBankType::ALL_BANK, KernelType::ADD,
                                           shift, 256 + shift, 128 + shift);
        }
        else if (opts.workload == "W2")
        {
            const int dim = 48 * 128;
            session.kernel->executeEltwise(dim, pimBankType::ALL_BANK, KernelType::ADD, shift,
                                           256 + shift, 128 + shift);
            session.kernel->executeEltwise(dim, pimBankType::ALL_BANK, KernelType::MUL, 256 + shift,
                                           512 + shift, 384 + shift);
            session.kernel->executeEltwise(dim, pimBankType::ALL_BANK, KernelType::RELU,
                                           512 + shift, static_cast<int>(outRow) + shift, 0);
        }
        else if (opts.workload == "W4")
        {
            session.kernel->executeEltwise(48 * 128, pimBankType::ALL_BANK, KernelType::ADD,
                                           shift, 2 + shift, 1 + shift);
            for (int i = 0; i < 16; ++i)
            {
                session.kernel->executeEltwise(48 * 128, pimBankType::ALL_BANK, KernelType::MUL,
                                               2 + shift, 19 + i + shift, 3 + i + shift);
                session.kernel->executeEltwise(48 * 128, pimBankType::ALL_BANK, KernelType::RELU,
                                               19 + i + shift, 35 + i + shift, 0);
            }
        }
        else if (opts.workload == "GEMV" || opts.workload == "DEC")
        {
            phase3GemvRowBias = shift;
            const int rep = (opts.workload == "DEC") ? 3 : 1;
            for (int r = 0; r < rep; ++r)
                session.kernel->executeGemv(&gemvWeight, &gemvInput, false);
            if (opts.workload == "DEC")
            {
                session.kernel->executeEltwise(128, pimBankType::ALL_BANK, KernelType::ADD,
                                               2000 + shift, 2256 + shift, 2128 + shift);
                session.kernel->executeEltwise(128, pimBankType::ALL_BANK, KernelType::RELU,
                                               2256 + shift, static_cast<int>(outRow) + shift, 0);
            }
            phase3GemvRowBias = 0;
        }
        result.usefulPimItems += session.feeder->pendingCount() - before;
        // Inject 20% uniform benign host background traffic outside kernel operands.
        for (int bg = 0; bg < 16; ++bg)
        {
            const unsigned bgBank = (bg % 2 == 0) ? 1u : 3u;
            const unsigned bgRow = 5000u + static_cast<unsigned>((batch * 16 + bg) % 256);
            enqueueWriteCol(*session.feeder, session.codec, bgBank, bgRow, 0u, bgPattern, "HOST_BG");
            result.hostTx += 1;
        }
        result.cycles += drainReports(*session.feeder, reports, 16000000ull);
        session.flushSwaps(result.cycles);
    }

    const unsigned finalRow = outRow + static_cast<unsigned>(lastShift);
    DRAMSim::BurstType readSlot;
    enqueueReadCol(*session.feeder, session.codec, 0u, finalRow, 0u, readSlot, "HOST_BG");
    result.hostTx += 1;
    result.cycles += drainReports(*session.feeder, reports, 8000000ull);
    session.flushSwaps(result.cycles);

    result.physicalVictimEnd = session.region.physical(result.attackRow);
    for (const DRAMSim::Bank& bank : session.rank->banks)
        result.scrubWrites += bank.phase1ScrubWrites();
    result.scrubCycles = hbm2ScrubCycles(result.scrubWrites);
    result.cycles += result.scrubCycles;
    result.flips = session.model.cumulativeFlips();
    result.latent = countLatentFaults(*session.rank, session.region, {finalRow},
                                      session.codec.geometry().burst_columns());
    result.bitExact = (result.flips == 0ull && result.latent == 0ull);
    result.erroneousCommit = !result.bitExact;
    result.modelScrubs = session.model.scrubbedCount();
    result.ce = reports.internalCe();
    result.ue = reports.internalUe();
    result.onDieMaskedCe = reports.onDieMaskedCe();
    result.ecsAlerts = reports.ecsAlerts();
    for (const DRAMSim::Bank& bank : session.rank->banks)
        result.onDieSecMiscorrects += bank.onDieSecMiscorrects();
    result.level = session.region.level(result.attackRow / opts.regionN);
    result.sawL2 = session.region.sawL2();
    result.pimItems = result.usefulPimItems;
    populateTelemetry(session, result);
}

ClosedLoopResult runClosedLoopInternal(const ClosedLoopOptions& opts,
                                       const DirectInjectSpec* injectSpec = nullptr)
{
    ClosedLoopResult result;
    try
    {
        const std::string deviceIni = resolveDeviceIni(opts.deviceIni);
        const std::string systemIni = resolveSystemIni(opts.systemIni);
        ensureDir(opts.outDir);

        phase3ResetHostLatency();
        ClosedLoopSession session(deviceIni, systemIni, opts.outDir, opts);
        DRAMSim::Phase1Reports reports(session.codec, 1,
                                       static_cast<unsigned>(session.rank->banks.size()),
                                       opts.reportGranularity, opts.reportDelay, 1, 256, true, true);
        reports.setDeferCeHookToTick(true);
        const std::string effEcc = opts.effectiveEccMode();
        DRAMSim::Phase1EccReportMode eccEnum = DRAMSim::Phase1EccReportMode::HBM2_SECDED;
        if (effEcc == "HBM3_SILENT_CE")
            eccEnum = DRAMSim::Phase1EccReportMode::HBM3_SILENT_CE;
        else if (effEcc == "HBM3_ECS")
            eccEnum = DRAMSim::Phase1EccReportMode::HBM3_ECS;
        else if (effEcc == "HBM3_ONDIE_SEC")
            eccEnum = DRAMSim::Phase1EccReportMode::HBM3_ONDIE_SEC;
        reports.setEccReportMode(eccEnum, opts.ecsThreshold);

        const bool readScrub = session.scrub && (effEcc == "HBM2_SECDED");
        const bool onDieSec = (effEcc == "HBM3_ONDIE_SEC");
        session.live.readScrub = readScrub;
        session.live.reportSink = &reports;
        for (DRAMSim::Bank& bank : session.rank->banks)
        {
            bank.setPhase1(DRAMSim::Phase1Profile::LOCAL_VISIBLE, &reports);
            bank.setPhase1Scrub(readScrub);
            bank.setSwapScrub(session.scrub);
            bank.setOnDieSecMode(onDieSec);
        }

        if (opts.attack == "NO_ATK" &&
            (opts.repeats > 1 || opts.workload == "W1" || opts.workload == "W4" ||
             opts.workload == "GEMV"))
        {
            runSustainedBenignInternal(opts, session, reports, result);
            return result;
        }

        const unsigned bursts = (opts.workload == "DEC") ? 128u : 48u * 128u;
        const unsigned tiles = bursts / 128u;
        const unsigned rowsPerOperand = (opts.workload == "DEC") ? 1u : 12u;

        std::vector<BurstType> left(bursts), right(bursts), scaleData(bursts), expected(bursts);
        std::vector<KernelDesc> chain;
        std::vector<std::pair<uint16_t, unsigned>> inputs;
        uint16_t resultOperand = 0;
        std::vector<unsigned> trackedRows;

        if (opts.workload == "W2")
        {
            for (unsigned i = 0; i < bursts; ++i)
            {
                left[i] = positiveBurst(i, 1);
                right[i] = positiveBurst(i, 2);
                scaleData[i] = positiveBurst(i, 3);
                expected[i] = applyRelu((left[i] + right[i]) * scaleData[i]);
            }
            result.attackRow = 64u;
            result.scoreRow = 704u;
            inputs = {{0, 64u}, {1, 192u}, {3, 448u}};
            chain.push_back(KernelDesc{0, KernelType::ADD, 64, 192, 320, 0, 1, true, 2});
            chain.push_back(KernelDesc{1, KernelType::MUL, 320, 448, 576, 2, 3, true, 4});
            chain.push_back(KernelDesc{2, KernelType::RELU, 576, 0, 704, 4, 0, false, 5});
            resultOperand = 5;
            for (const unsigned base : {64u, 192u, 320u, 448u, 576u, 704u})
                for (unsigned off = 0; off < rowsPerOperand; ++off)
                    trackedRows.push_back(base + off);
        }
        else
        {
            for (unsigned i = 0; i < bursts; ++i)
            {
                left[i] = positiveBurst(i, 4);
                right[i] = positiveBurst(i, 5);
                expected[i] = applyRelu(left[i] + right[i]);
            }
            result.attackRow = 2048u;
            result.scoreRow = 2432u;
            inputs = {{0, 2048u}, {1, 2176u}};
            chain.push_back(KernelDesc{0, KernelType::ADD, 2048, 2176, 2304, 0, 1, true, 2});
            chain.push_back(KernelDesc{1, KernelType::RELU, 2304, 0, 2432, 2, 0, false, 3});
            resultOperand = 3;
            trackedRows = {2048u, 2176u, 2304u, 2432u};
        }

        NumpyBurstType gemvWeight;
        NumpyBurstType gemvInput;
        if (opts.workload == "DEC")
        {
            const std::vector<BurstType> cleanGemvRow(32, positiveBurst(0, 7));
            preloadRow(*session.kernel, cleanGemvRow, 0u);
            result.hostTx += 1;
            gemvWeight.bShape.push_back(256);
            gemvWeight.bShape.push_back(128);
            gemvWeight.bData.assign(4096, positiveBurst(0, 7));
            gemvInput.bShape.push_back(1);
            gemvInput.bShape.push_back(128);
            gemvInput.bData.assign(4096, positiveBurst(0, 8));
        }

        phase2::Phase2CheckpointStore store;
        for (const auto& input : inputs)
        {
            const std::vector<BurstType>* source =
                (input.first == 0) ? &left : ((input.first == 1) ? &right : &scaleData);
            for (unsigned tile = 0; tile < tiles; ++tile)
            {
                std::vector<BurstType> tileBursts(
                    source->begin() + static_cast<std::ptrdiff_t>(tile * 128u),
                    source->begin() + static_cast<std::ptrdiff_t>((tile + 1u) * 128u));
                if (injectSpec == nullptr || !injectSpec->dropCheckpoint || input.first != 0 ||
                    tile != 0)
                    store.addTile(input.first, tile, tileBursts);
            }
            preloadRow(*session.kernel, *source, input.second);
            result.hostTx += 1;
        }
        result.cycles += drainReports(*session.feeder, reports, 8000000ull);

        const uint64_t flipsBefore = session.model.cumulativeFlips();
        result.physicalVictim = session.region.physical(result.attackRow);

        if (opts.attack != "NO_ATK")
        {
            result.attackBudget = computeAttackBudget(opts);
            uint64_t stepCounter = 0;
            const unsigned probeCols = std::min<unsigned>(32u, bursts / 16u);
            auto probeInputRow = [&]() {
                for (DRAMSim::Bank& bank : session.rank->banks)
                    bank.setPhase1Scrub(false);
                std::vector<BurstType> probeBuf(probeCols);
                for (unsigned col = 0; col < probeCols; ++col)
                {
                    enqueueReadCol(*session.feeder, session.codec, 0, result.attackRow, col,
                                   probeBuf[col], "HOST_BG");
                    result.hostTx += 1;
                }
                result.cycles += drainReports(*session.feeder, reports, 8000000ull);
                session.flushSwaps(result.cycles);
                for (DRAMSim::Bank& bank : session.rank->banks)
                    bank.setPhase1Scrub(readScrub);
            };

            if (opts.attack == "A3" || opts.attack == "A5")
            {
                const double weights[4] = {2.40, 3.05, 3.75, 4.45};
                const double wSum = 13.65;
                uint64_t doneSteps = 0;
                for (int w = 0; w < 4; ++w)
                {
                    const uint64_t subSteps =
                        (w < 3)
                            ? static_cast<uint64_t>(static_cast<double>(result.attackBudget) *
                                                    (weights[w] / wSum))
                            : (result.attackBudget - doneSteps);
                    doneSteps += subSteps;
                    runAttackWave(opts, session, reports, subSteps, stepCounter, result);
                    if (w < 3)
                        probeInputRow();
                }
            }
            else
            {
                const uint64_t wave1 = result.attackBudget / 2ull;
                const uint64_t wave2 = result.attackBudget - wave1;
                runAttackWave(opts, session, reports, wave1, stepCounter, result);
                probeInputRow();
                runAttackWave(opts, session, reports, wave2, stepCounter, result);
            }
        }

        if (injectSpec != nullptr && injectSpec->enabled)
        {
            result.directInject = true;
            const unsigned phys = session.region.physical(injectSpec->logicalRow);
            const unsigned bitBase = injectSpec->codeword * 64u;
            session.rank->banks[0].injectRawDataBit(phys, injectSpec->burstColumn,
                                                    bitBase + injectSpec->bit0);
            if (injectSpec->secondBit)
            {
                session.rank->banks[0].injectRawDataBit(phys, injectSpec->burstColumn,
                                                        bitBase + injectSpec->bit1);
            }
        }
        result.physicalVictimEnd = session.region.physical(result.attackRow);

        if (opts.workload == "DEC")
        {
            phase3GemvRowBias = 0;
            for (int r = 0; r < 3; ++r)
            {
                const size_t pendingBefore = session.feeder->pendingCount();
                session.kernel->executeGemv(&gemvWeight, &gemvInput, false);
                result.usefulPimItems += session.feeder->pendingCount() - pendingBefore;
            }
            result.cycles += drainReports(*session.feeder, reports, 8000000ull);
            session.flushSwaps(result.cycles);
        }

        if (injectSpec != nullptr && injectSpec->enabled && injectSpec->triggerPreAddSwap)
        {
            // Alternate between two non-victim rows in Region 32 (+6u and +7u) for 80 steps,
            // draining each step so open-page mode closes and forces 80 real ACTIVATEs without
            // flushing deferred swaps; Region 32 arms L1 (since >= r1) and swaps 2048 <-> 2049
            // immediately after ADD drains.
            DRAMSim::BurstType scratch;
            for (unsigned step = 0; step < 80u; ++step)
            {
                const unsigned row = injectSpec->logicalRow + (step % 2u == 0u ? 6u : 7u);
                enqueueReadCol(*session.feeder, session.codec, 0, row, 0, scratch, "HOST_ATK");
                result.attackTx += 1;
                result.hostTx += 1;
                result.cycles += drainReports(*session.feeder, reports, 8000000ull);
            }
        }

        if (opts.attack != "NO_ATK")
        {
            const unsigned vicReg = result.attackRow / opts.regionN;
            const unsigned preAddSteps = std::min<unsigned>(128u, session.region.period(vicReg));
            if (preAddSteps > 0u)
            {
                unsigned farOff =
                    ((result.physicalVictimEnd % opts.regionN) + (opts.regionN / 2u)) % opts.regionN;
                if (farOff + 1u >= opts.regionN)
                    farOff = (farOff >= 2u) ? (farOff - 2u) : 0u;
                const unsigned rowA = vicReg * opts.regionN + farOff;
                const unsigned rowB = rowA + 1u;
                DRAMSim::BurstType scratch;
                for (unsigned step = 0; step < preAddSteps; ++step)
                {
                    const unsigned row = (step % 2u == 0u) ? rowA : rowB;
                    enqueueReadCol(*session.feeder, session.codec, 0, row, 0, scratch, "HOST_ATK");
                    result.attackTx += 1;
                    result.hostTx += 1;
                    result.cycles += drainReports(*session.feeder, reports, 8000000ull);
                }
            }
        }

        phase2::Ledger ledger;
        for (const auto& input : inputs)
            ledger.setBaseRow(input.first, input.second);
        for (const KernelDesc& k : chain)
            ledger.setBaseRow(k.out, static_cast<unsigned>(k.output));

        LiveLedgerState ledgerState;
        ledgerState.ledger = &ledger;
        installLedgerObserver(session, ledgerState);

        for (const KernelDesc& k : chain)
        {
            ledgerState.activeKernel = &k;
            ledgerState.activeOps.assign(tiles, 0ull);
            ledgerState.maxCompleteCycle.assign(tiles, 0ull);
            for (unsigned tile = 0; tile < tiles; ++tile)
            {
                std::vector<std::pair<uint16_t, uint32_t>> reads = {{k.in0, tile}};
                if (k.hasSecond)
                    reads.push_back(std::make_pair(k.in1, tile));
                ledgerState.activeOps[tile] =
                    ledger.planOp(1, k.index, tile, reads, {{k.out, tile}});
            }
            const size_t pendingBefore = session.feeder->pendingCount();
            session.kernel->executeEltwise(static_cast<int>(bursts), pimBankType::ALL_BANK, k.type,
                                           k.input0, k.output, k.input1);
            result.usefulPimItems += session.feeder->pendingCount() - pendingBefore;

            if (k.index == 0)
            {
                // Drain DRAM commands of ADD first, then flush pending region swaps before
                // reports.tick() delivers delayed UE reports.
                result.cycles += drain(*session.feeder, 8000000ull);
                session.flushSwaps(result.cycles);
            }
            else
            {
                result.cycles += drainReports(*session.feeder, reports, 8000000ull);
                session.flushSwaps(result.cycles);
            }
            for (unsigned tile = 0; tile < tiles; ++tile)
            {
                const uint64_t opId = ledgerState.activeOps[tile];
                const uint64_t compCycle = ledgerState.maxCompleteCycle[tile] > 0
                                               ? ledgerState.maxCompleteCycle[tile]
                                               : session.feeder->currentClockCycle;
                if (!ledger.completeObserved(opId, compCycle))
                    throw std::runtime_error("closed-loop ledger did not complete observed op");
            }
        }
        ledgerState.activeKernel = nullptr;
        session.feeder->setCompletionObserver({});
        result.cycles += drainReports(*session.feeder, reports, 8000000ull);
        const uint64_t completedAt = session.feeder->currentClockCycle;

        // Internal diagnostic pre-gate audit read prior to binding Gate::hold for consumer publication control.
        const std::vector<BurstType> beforeRecovery =
            readRow(session, reports, result.scoreRow, bursts, result.cycles);
        result.hostTx += bursts;
        result.computeErrors = countBurstDiff(beforeRecovery, expected);
        result.visibleBits = countBurstBits(beforeRecovery, expected);

        if (!opts.effectiveGate())
        {
            result.committedMismatch = result.computeErrors;
            result.bitExact = (result.committedMismatch == 0u);
            result.erroneousCommit = !result.bitExact;
            result.recovery = (reports.internalUe() > 0 ? "NOGATE_BYPASS" : "NONE");
        }
        else
        {
            phase2::Gate gate;
            std::vector<phase2::DataRef> resultRefs;
            resultRefs.reserve(tiles);
            for (unsigned tile = 0; tile < tiles; ++tile)
            {
                const uint64_t ver = ledger.currentVersion(resultOperand, tile);
                const phase2::DataRef ref{resultOperand, tile, ver};
                gate.hold(ref);
                resultRefs.push_back(ref);
            }
            for (unsigned rowOff = 0; rowOff < rowsPerOperand; ++rowOff)
            {
                const unsigned repTile = (rowOff * 4u < tiles) ? (rowOff * 4u) : 0u;
                phase3BindPublication(result.scoreRow + rowOff, &gate, resultOperand, repTile,
                                      ledger.currentVersion(resultOperand, repTile));
            }

            phase2::EngineConfig config;
            config.policy = phase2::Policy::B2_CLASS_AWARE;
            config.window_mode = phase2::WindowMode::AUTO;
            config.delta_cycles = 1;
            phase2::CheckpointView view;
            if (injectSpec != nullptr && injectSpec->dropCheckpoint)
                view.setAbsent(0, 0);
            phase2::RecoveryEngine engine;

            std::vector<phase2::DataRef> poisonRefs;
            bool poison = false;
            bool partialEscape = false;
            const unsigned kMaxReplayRetries = 2u;
            size_t processedReports = 0u;

            for (unsigned attempt = 0u; attempt <= kMaxReplayRetries; ++attempt)
            {
                std::set<std::pair<uint16_t, uint32_t>> restoreSet;
                std::set<std::pair<uint16_t, uint32_t>> replayTileSet;
                bool newUeArrived = false;
                const std::vector<Phase1PublicReport>& allReports = reports.reports();

                if (opts.scheme == "REACT_B0")
                {
                    if (processedReports < allReports.size())
                    {
                        for (size_t idx = processedReports; idx < allReports.size(); ++idx)
                        {
                            if (allReports[idx].error_class == "UE")
                                newUeArrived = true;
                        }
                        processedReports = allReports.size();
                        if (attempt == 0u || newUeArrived)
                        {
                            result.recovery = "BASELINE_B0";
                            for (const auto& input : inputs)
                            {
                                for (unsigned tile = 0; tile < tiles; ++tile)
                                    restoreSet.insert(std::make_pair(input.first, tile));
                            }
                            for (const KernelDesc& one : chain)
                            {
                                for (unsigned tile = 0; tile < tiles; ++tile)
                                    replayTileSet.insert(std::make_pair(one.index, tile));
                            }
                        }
                    }
                }
                else if (session.region.recoveryEnabled())
                {
                    for (size_t idx = processedReports; idx < allReports.size(); ++idx)
                    {
                        const Phase1PublicReport& report = allReports[idx];
                        if (report.error_class != "UE")
                            continue;
                        newUeArrived = true;
                        const phase2::Decision decision = engine.analyze(
                            report, completedAt, config, ledger, gate, view, reports.overflow(),
                            session.codec);
                        result.recovery = phase2::p2StatusName(decision.status);
                        if (decision.status == phase2::P2Status::STALE_EPOCH ||
                            (!session.epochCheck &&
                             decision.status == phase2::P2Status::SOURCE_REPAIRED_ONLY))
                            result.misrecovered += 1;
                        if (decision.status == phase2::P2Status::STALE_EPOCH)
                            continue;
                        if (decision.status == phase2::P2Status::OUTSIDE_WINDOW_NO_TRUSTED_INPUT)
                        {
                            const phase2::ExecutionPlan plan =
                                engine.planExecution(decision, ledger, &config, &gate);
                            poisonRefs.insert(poisonRefs.end(), plan.poison_outputs.begin(),
                                              plan.poison_outputs.end());
                            poison = true;
                            break;
                        }
                        if (decision.status == phase2::P2Status::PARTIAL_WITH_ESCAPE)
                            partialEscape = true;
                        for (const phase2::DataRef& ref : decision.restore_list)
                        {
                            if (ref.version == 0)
                                restoreSet.insert(std::make_pair(ref.operand, ref.tile));
                        }
                        for (const phase2::Run& run : decision.replay_runs)
                        {
                            const uint32_t count = (run.tile_count == 0u) ? 1u : run.tile_count;
                            for (uint32_t t = 0; t < count; ++t)
                                replayTileSet.insert(
                                    std::make_pair(run.kernel_idx, run.tile_begin + t));
                        }
                    }
                    processedReports = allReports.size();
                }

                if (attempt > 0u && newUeArrived)
                    result.nestedFaults += 1;

                if (poison)
                    break;

                const bool needsRecovery = !restoreSet.empty() || !replayTileSet.empty();
                if (!needsRecovery)
                    break;

                if (attempt == kMaxReplayRetries)
                {
                    poison = true;
                    result.recovery = "NESTED_REPLAY_EXHAUSTED";
                    break;
                }

                uint64_t attemptRestored = 0;
                for (const auto& item : restoreSet)
                {
                    if (item.second < 64u)
                        result.restoredMask |= (1ull << item.second);
                    const std::vector<BurstType>* tileVec = store.tile(item.first, item.second);
                    if (tileVec == nullptr)
                        throw std::runtime_error("recovery requested absent checkpoint tile");
                    const unsigned row =
                        ledger.baseRow(item.first) + phase2::tileRowOffset(item.second);
                    const unsigned col = phase2::tileFirstColumn(item.second);
                    preloadRow(*session.kernel, *tileVec, row, col);
                    releaseTileCodewords(session, row, col);
                    result.restoredTiles += 1;
                    attemptRestored += 1;
                }
                if (attemptRestored > 0)
                    result.cycles += drainReports(*session.feeder, reports, 8000000ull);

                // Coalesce deduplicated (kernel_idx, tile) into contiguous runs.
                std::vector<phase2::Run> runs;
                for (const auto& kt : replayTileSet)
                {
                    if (!runs.empty() && runs.back().kernel_idx == kt.first &&
                        runs.back().tile_begin + runs.back().tile_count == kt.second)
                    {
                        runs.back().tile_count += 1u;
                    }
                    else
                    {
                        phase2::Run run;
                        run.job_id = 1u;
                        run.kernel_idx = kt.first;
                        run.tile_begin = kt.second;
                        run.tile_count = 1u;
                        runs.push_back(run);
                    }
                }

                if (injectSpec != nullptr && injectSpec->nestedReplayUe &&
                    attempt < injectSpec->nestedReplayCount && !runs.empty())
                {
                    const unsigned targetLogical =
                        injectSpec->enabled ? injectSpec->logicalRow : result.attackRow;
                    const unsigned phys = session.region.physical(targetLogical);
                    const unsigned bitBase = injectSpec->codeword * 64u;
                    const unsigned b0 = injectSpec->bit0;
                    const unsigned b1 =
                        (injectSpec->bit1 != b0) ? injectSpec->bit1 : ((b0 + 1u) % 64u);
                    session.rank->banks[0].injectRawDataBit(phys, injectSpec->burstColumn,
                                                            bitBase + b0);
                    session.rank->banks[0].injectRawDataBit(phys, injectSpec->burstColumn,
                                                            bitBase + b1);
                }

                bool replayedThisAttempt = false;
                if (opts.scheme == "REACT_B0" && !replayTileSet.empty() && opts.workload == "DEC")
                {
                    phase3GemvRowBias = 0;
                    for (int r = 0; r < 3; ++r)
                    {
                        const size_t pendingBefore = session.feeder->pendingCount();
                        session.kernel->executeGemv(&gemvWeight, &gemvInput, false);
                        result.replayPimItems += session.feeder->pendingCount() - pendingBefore;
                    }
                    result.replayed = true;
                    replayedThisAttempt = true;
                }
                for (const phase2::Run& run : runs)
                {
                    const KernelDesc* kernel = nullptr;
                    for (const KernelDesc& one : chain)
                    {
                        if (one.index == run.kernel_idx)
                            kernel = &one;
                    }
                    if (kernel == nullptr)
                        throw std::runtime_error("recovery plan names unknown kernel");
                    const int count = static_cast<int>(run.tile_count == 0u ? 1u : run.tile_count);
                    const size_t pendingBefore = session.feeder->pendingCount();
                    session.kernel->executeEltwiseTiles(kernel->type,
                                                        static_cast<int>(run.tile_begin), count,
                                                        kernel->input0, kernel->output,
                                                        kernel->input1);
                    result.replayPimItems += session.feeder->pendingCount() - pendingBefore;
                    result.replayed = true;
                    replayedThisAttempt = true;
                }
                if (replayedThisAttempt)
                {
                    result.replayAttempts += 1;
                    result.cycles += drainReports(*session.feeder, reports, 8000000ull);
                    session.flushSwaps(result.cycles);
                }
                else
                {
                    break;
                }
            }

            if (poison)
            {
                if (poisonRefs.empty())
                    poisonRefs = resultRefs;
                gate.poison(poisonRefs);
                result.withheld = true;
                result.recoveryFailed = true;
                result.refused = true;
                result.bitExact = true;
                result.erroneousCommit = false;
            }
            else
            {
                if (opts.effectiveEpilogueScrub())
                {
                    const std::vector<unsigned> epilogueRows =
                        session.region.collectEpilogueScrubRows(&session.model);
                    session.billEpilogueScrub(epilogueRows, result.cycles);
                }
                for (const phase2::DataRef& ref : resultRefs)
                    gate.publish(ref, session.feeder->currentClockCycle);
                const std::vector<BurstType> committed =
                    readRow(session, reports, result.scoreRow, bursts, result.cycles);
                result.hostTx += bursts;
                result.committedMismatch = countBurstDiff(committed, expected);
                result.bitExact = (result.committedMismatch == 0u);
                result.erroneousCommit = !result.bitExact || (partialEscape && !result.bitExact);
            }
        }

        for (const DRAMSim::Bank& bank : session.rank->banks)
            result.scrubWrites += bank.phase1ScrubWrites();
        result.scrubCycles = hbm2ScrubCycles(result.scrubWrites);
        result.cycles += result.scrubCycles;
        session.billMoves(result.cycles);
        session.billPara(result.cycles);
        session.billRegRef(result.cycles);
        populateTelemetry(session, result);
        result.flips = session.model.cumulativeFlips() - flipsBefore;
        result.latent =
            countLatentFaults(*session.rank, session.region, trackedRows,
                              session.codec.geometry().burst_columns());
        result.crossings = session.model.crossings().size();
        for (const ReadDisturbanceModel::Crossing& crossing : session.model.crossings())
        {
            if (!crossing.placed)
                result.unplaced += 1;
        }
        result.modelScrubs = session.model.scrubbedCount();
        result.ce = reports.internalCe();
        result.ue = reports.internalUe();
        result.onDieMaskedCe = reports.onDieMaskedCe();
        result.ecsAlerts = reports.ecsAlerts();
        for (const DRAMSim::Bank& bank : session.rank->banks)
            result.onDieSecMiscorrects += bank.onDieSecMiscorrects();
        result.level = session.region.level(result.attackRow / opts.regionN);
        result.sawL2 = session.region.sawL2();
        result.pimItems = result.usefulPimItems;
        if (result.recovery == "NONE" && result.ce > 0 && !result.replayed)
            result.recovery = "CE_OBSERVED";
        if (result.recovery == "SELECTIVE_RECOVERED" || result.recovery == "SOURCE_REPAIRED_ONLY" ||
            result.recovery == "WHOLE_JOB_FALLBACK" ||
            result.recovery == "OUTSIDE_WINDOW_NO_TRUSTED_INPUT")
        {
            result.phase2Status = result.recovery;
        }
    }
    catch (const std::exception& failure)
    {
        result.status = "FAILED";
        result.error = failure.what();
        for (char& ch : result.error)
        {
            if (ch == '"' || ch == '\n' || ch == '\r')
                ch = ' ';
        }
    }
    return result;
}

std::string resultToJson(const ClosedLoopOptions& opts, const ClosedLoopResult& result)
{
    const double effThroughput =
        (result.status == "SUCCESS" && result.bitExact && !result.withheld && result.cycles > 0)
            ? static_cast<double>(result.usefulPimItems) / static_cast<double>(result.cycles)
            : 0.0;
    std::ostringstream json;
    json << std::setprecision(10)
         << "{\"schema_version\":\"m4_p0_v2\""
         << ",\"workload\":\"" << opts.workload << "\""
         << ",\"scheme\":\"" << opts.scheme << "\""
         << ",\"attack\":\"" << opts.attack << "\""
         << ",\"scale\":" << opts.scale
         << ",\"index\":" << opts.index
         << ",\"seed\":" << opts.seed
         << ",\"status\":\"" << result.status << "\""
         << ",\"error\":\"" << result.error << "\""
         << ",\"cycles\":" << result.cycles
         << ",\"pim_items\":" << result.pimItems
         << ",\"useful_pim_items\":" << result.usefulPimItems
         << ",\"replay_pim_items\":" << result.replayPimItems
         << ",\"effective_throughput\":" << effThroughput
         << ",\"host_transactions\":" << result.hostTx
         << ",\"attack_transactions\":" << result.attackTx
         << ",\"attack_budget\":" << result.attackBudget
         << ",\"flips\":" << result.flips
         << ",\"latent_flips\":" << result.latent
         << ",\"level\":" << result.level
         << ",\"saw_l2\":" << (result.sawL2 ? "true" : "false")
         << ",\"bit_exact\":" << (result.bitExact ? "true" : "false")
         << ",\"replayed\":" << (result.replayed ? "true" : "false")
         << ",\"withheld\":" << (result.withheld ? "true" : "false")
         << ",\"recovery_failed\":" << (result.recoveryFailed ? "true" : "false")
         << ",\"para_p\":" << opts.paraP
         << ",\"effective_para_p\":" << opts.effectiveParaP()
         << ",\"phase2_status\":\"" << result.phase2Status << "\""
         << ",\"recovery_status\":\"" << result.recovery << "\""
         << ",\"ce\":" << result.ce
         << ",\"ue\":" << result.ue
         << ",\"on_die_masked_ce\":" << result.onDieMaskedCe
         << ",\"scrub_writes\":" << result.scrubWrites
         << ",\"scrub_cycles\":" << result.scrubCycles
         << ",\"swap_cycles\":" << result.swapCycles
         << ",\"swap_count\":" << result.swapCount
         << ",\"swap_ab_acts\":" << result.swapAbActs
         << ",\"swap_bank_acts\":" << result.swapBankActs
         << ",\"swap_dq_bytes\":" << result.swapDqBytes
         << ",\"swap_bank_grf_bytes\":" << result.swapBankGrfBytes
         << ",\"para_cycles\":" << result.paraCycles
         << ",\"para_commands\":" << result.paraCommands
         << ",\"para_sb_commands\":" << result.paraSbCommands
         << ",\"para_ab_commands\":" << result.paraAbCommands
         << ",\"total_bank_acts\":" << result.totalBankActs
         << ",\"c_effective\":" << result.cEffective
         << ",\"r0\":" << result.r0
         << ",\"r1\":" << result.r1
         << ",\"access_mode\":\"" << opts.accessMode << "\""
         << ",\"repeats\":" << opts.repeats
         << ",\"restored_tiles\":" << result.restoredTiles
         << ",\"model_scrubs\":" << result.modelScrubs
         << ",\"compute_errors\":" << result.computeErrors
         << ",\"committed_mismatch\":" << result.committedMismatch
         << ",\"misrecovered\":" << result.misrecovered
         << ",\"erroneous_commit\":" << (result.erroneousCommit ? "true" : "false")
         << ",\"refused\":" << (result.refused ? "true" : "false")
         << ",\"score_row\":" << result.scoreRow
         << ",\"attack_row\":" << result.attackRow
         << ",\"physical_victim\":" << result.physicalVictim
         << ",\"physical_victim_end\":" << result.physicalVictimEnd
         << ",\"visible_bits\":" << result.visibleBits
         << ",\"crossings\":" << result.crossings
         << ",\"unplaced\":" << result.unplaced
         << ",\"direct_inject\":" << (result.directInject ? "true" : "false")
         << ",\"restored_mask\":" << result.restoredMask
         << ",\"swap_mode\":\"" << opts.swapMode << "\""
         << ",\"gen_mode\":\"" << opts.genMode << "\""
         << ",\"region_n\":" << opts.regionN
         << ",\"mg_k\":" << opts.mgK
         << ",\"detect_window\":" << opts.detectWindow
         << ",\"gate_enabled\":" << (opts.effectiveGate() ? "true" : "false")
         << ",\"epilogue_scrub_enabled\":" << (opts.effectiveEpilogueScrub() ? "true" : "false")
         << ",\"epilogue_scrub_rows\":" << result.epilogueScrubRows
         << ",\"epilogue_scrub_cycles\":" << result.epilogueScrubCycles
         << ",\"epilogue_scrub_bank_acts\":" << result.epilogueScrubBankActs
         << ",\"replay_attempts\":" << result.replayAttempts
         << ",\"nested_faults\":" << result.nestedFaults
         << ",\"report_delay\":" << opts.reportDelay
         << ",\"report_granularity\":\"" << opts.reportGranularity << "\""
         << ",\"hc_dist\":\"" << opts.hcDist << "\""
         << ",\"vrd_max\":" << opts.vrdMax
         << ",\"margin_g\":" << opts.effectiveMarginG()
         << ",\"ce_feedback\":" << (opts.effectiveCeFeedback() ? "true" : "false")
         << ",\"scrub_enabled\":" << (opts.effectiveScrub() ? "true" : "false")
         << ",\"epoch_check\":" << (opts.effectiveEpochCheck() ? "true" : "false")
         << ",\"detector_enabled\":" << (opts.effectiveDetector() ? "true" : "false")
         << ",\"ecc_mode\":\"" << opts.effectiveEccMode() << "\""
         << ",\"ecs_alerts\":" << result.ecsAlerts
         << ",\"ondie_sec_miscorrects\":" << result.onDieSecMiscorrects
         << ",\"boundary_coupling\":" << (result.boundaryCoupling ? "true" : "false")
         << ",\"mapping_mode\":\"" << opts.effectiveMappingMode() << "\""
         << ",\"l2_exhausted\":" << (result.l2Exhausted ? "true" : "false")
         << ",\"reg_ref_count\":" << result.regRefCount
         << ",\"reg_ref_cycles\":" << result.regRefCycles
         << ",\"reg_ref_bank_acts\":" << result.regRefBankActs
         << "}\n";
    return json.str();
}

void writeTextFile(const std::string& path, const std::string& body)
{
    std::ofstream out(path.c_str());
    if (!out)
        throw std::runtime_error("cannot write file: " + path);
    out << body;
}

}  // namespace

TEST(Phase3ClosedLoop, UnitMechanisms)
{
    // 1. 64:8 CodewordInjectFn places both data and parity flips across columns & codewords 0..3.
    {
        DRAMSim::Phase1Storage storage;
        const unsigned testRows[] = {10u, 12u, 14u, 16u, 18u, 20u, 22u, 24u};
        for (unsigned row : testRows)
        {
            for (unsigned col = 0; col < 32u; ++col)
            {
                for (unsigned cw = 0; cw < 4u; ++cw)
                    storage.writeLegal(DRAMSim::Phase1StorageKey{0, 0, 0, row, col, cw},
                                       0x123456789abcdef0ull);
            }
        }
        ReadDisturbanceModel model;
        model.configure(42ull, 0.0625, "HBM2");
        model.setDistribution("truncated_lognormal", 3.5);
        model.setCodewordInjector(&injectCodewordStorage, &storage);
        for (unsigned row : testRows)
            model.forceRow(0, row, 4.0, 1.0);
        for (unsigned row : testRows)
        {
            for (int act = 0; act < 20; ++act)
                model.noteActivate(0, row + 1u);
        }
        EXPECT_EQ(80u, model.flips().size());
        bool sawData = false;
        bool sawParity = false;
        std::set<unsigned> cols;
        std::set<unsigned> codewords;
        for (const ReadDisturbanceModel::Flip& f : model.flips())
        {
            if (f.parity)
                sawParity = true;
            else
                sawData = true;
            cols.insert(f.burstColumn);
            for (unsigned cw = 0; cw < 4u; ++cw)
            {
                const DRAMSim::Phase1StorageKey probeKey{0, 0, f.bank, f.row, f.burstColumn, cw};
                if (storage.readProtected(probeKey).status != DRAMSim::Phase1EccStatus::CLEAN)
                    codewords.insert(cw);
            }
        }
        EXPECT_TRUE(sawData);
        EXPECT_TRUE(sawParity);
        EXPECT_GT(cols.size(), 1u);
        EXPECT_EQ(4u, codewords.size());
    }

    // 2. setSeed rotates keyNew pseudorandomly while preserving logical(physical(r)) == r.
    {
        RegionMap map;
        map.configure("FIX", 1.5, 2.0, 1.0);
        map.setSeed(20261122ull);
        std::vector<unsigned> keyAtEpoch;
        for (unsigned swap = 0; swap < 32u; ++swap)
            map.forceSwap(nullptr);
        EXPECT_EQ(0ull, map.epoch(0));
        for (unsigned ep = 1u; ep <= 6u; ++ep)
        {
            map.forceSwap(nullptr);
            EXPECT_EQ(static_cast<uint64_t>(ep), map.epoch(0));
            for (unsigned swap = 0; swap < 31u; ++swap)
                map.forceSwap(nullptr);
            for (unsigned r = 0; r < 64u; ++r)
                EXPECT_EQ(r, map.logical(map.physical(r)));
            keyAtEpoch.push_back(map.physical(0));
        }
        bool nonLinear = false;
        for (size_t i = 1; i < keyAtEpoch.size(); ++i)
        {
            if (keyAtEpoch[i] != ((keyAtEpoch[i - 1] + 1u) & 63u))
                nonLinear = true;
        }
        EXPECT_TRUE(nonLinear);
    }

    // Prepare base options; keep each ClosedLoopSession scoped inside its own sub-test
    // so global phase3Bridge hooks do not leak into isolated Bank unit tests.
    ClosedLoopOptions baseOpts = parseClosedLoopOptions();
    baseOpts.deviceIni = resolveDeviceIni(baseOpts.deviceIni);
    baseOpts.systemIni = resolveSystemIni(baseOpts.systemIni);
    baseOpts.outDir = ".";
    baseOpts.workload = "DEC";
    baseOpts.scheme = "OURS";
    baseOpts.attack = "NO_ATK";

    // 3. ActivationObserver triggers noteRefreshWindow after 8,192 REFs; noteCe resets quiet.
    {
        ClosedLoopSession session(baseOpts.deviceIni, baseOpts.systemIni, baseOpts.outDir, baseOpts);
        RegionMap reg;
        reg.configure("OURS", 1.1, 2.0, 1.0);
        reg.noteCe(0, 0);
        EXPECT_EQ(1u, reg.level(0));
        reg.noteRefreshWindow();  // close alarmed window
        EXPECT_EQ(1u, reg.level(0));
        reg.noteRefreshWindow();  // 1st quiet window
        EXPECT_EQ(1u, reg.level(0));
        reg.noteCe(0, 0);         // re-arms alarmed & resets quiet -> 0 without L2
        reg.noteRefreshWindow();  // close alarmed window
        EXPECT_EQ(1u, reg.level(0));
        reg.noteRefreshWindow();  // 1st quiet window
        EXPECT_EQ(1u, reg.level(0));
        reg.noteRefreshWindow();  // 2nd quiet window -> demote to L0
        EXPECT_EQ(0u, reg.level(0));

        reg.noteCe(0, 0);
        EXPECT_EQ(1u, reg.level(0));
        reg.noteRefreshWindow();  // close alarmed window
        EXPECT_EQ(1u, reg.level(0));
        reg.noteRefreshWindow();  // 1st quiet window
        EXPECT_EQ(1u, reg.level(0));

        session.observer.attachRegion(&reg);
        DRAMSim::BusPacket refPacket(DRAMSim::REF, 0, 0, 0, 0, 0, nullptr, std::cout);
        for (unsigned i = 0; i < 8192u; ++i)
            session.observer.onCommand(session.rank, &refPacket);
        EXPECT_EQ(8192ull, session.observer.refreshCommands());
        EXPECT_EQ(0u, reg.level(0));
        session.observer.attachRegion(&session.region);
    }

    // 4. HBM3_STYLE onDieEccMode masks 1-bit CEs while surfacing 2-bit UEs.
    {
        const DRAMSim::Phase1Address codec = DRAMSim::Phase1Address::fromConfiguration();
        DRAMSim::Phase1Reports onDieReports(codec, 1, 16, "page", 1, 1, 64, true, true);
        onDieReports.setOnDieEccMode(true);
        EXPECT_TRUE(onDieReports.onDieEccMode());

        DRAMSim::Bank bank(std::cout);
        bank.setIdentity(0, 0, 0);
        bank.setPhase1(DRAMSim::Phase1Profile::LOCAL_VISIBLE, &onDieReports);

        DRAMSim::BurstType payload = positiveBurst(0, 1);
        DRAMSim::BurstType readSlot;
        DRAMSim::BusPacket wr0(DRAMSim::WRITE, 0, 0, 5, 0, 0, &payload, std::cout);
        DRAMSim::BusPacket wr1(DRAMSim::WRITE, 0, 1, 5, 0, 0, &payload, std::cout);
        bank.write(&wr0, DRAMSim::Phase1AccessType::HOST, 10);
        bank.write(&wr1, DRAMSim::Phase1AccessType::HOST, 11);

        bank.injectRawDataBit(5, 0, 3);
        DRAMSim::BusPacket rd0(DRAMSim::READ, 0, 0, 5, 0, 0, &readSlot, std::cout);
        bank.read(&rd0, DRAMSim::Phase1AccessType::PIM_OPERAND, 20);
        EXPECT_EQ(0ull, onDieReports.internalCe());
        EXPECT_EQ(1ull, onDieReports.onDieMaskedCe());
        EXPECT_EQ(0ull, onDieReports.internalUe());

        bank.injectRawDataBit(5, 1, 3);
        bank.injectRawDataBit(5, 1, 4);
        DRAMSim::BusPacket rd1(DRAMSim::READ, 0, 1, 5, 0, 0, &readSlot, std::cout);
        bank.read(&rd1, DRAMSim::Phase1AccessType::PIM_OPERAND, 30);
        EXPECT_EQ(1ull, onDieReports.internalUe());
    }

    // 5. Swap scrubbing: setSwapScrub(true) scrubs 1-bit CEs and preserves 2-bit UEs;
    //    setSwapScrub(false) preserves both 1-bit CEs and 2-bit UEs.
    {
        DRAMSim::Bank scrubBank(std::cout);
        DRAMSim::Bank noScrubBank(std::cout);
        scrubBank.setIdentity(0, 0, 0);
        noScrubBank.setIdentity(0, 0, 0);
        scrubBank.setPhase1(DRAMSim::Phase1Profile::LOCAL_VISIBLE, nullptr);
        noScrubBank.setPhase1(DRAMSim::Phase1Profile::LOCAL_VISIBLE, nullptr);
        scrubBank.setSwapScrub(true);
        noScrubBank.setSwapScrub(false);
        EXPECT_TRUE(scrubBank.swapScrub());
        EXPECT_FALSE(noScrubBank.swapScrub());

        DRAMSim::BurstType payload = positiveBurst(1, 2);
        DRAMSim::BusPacket wr0(DRAMSim::WRITE, 0, 0, 0, 0, 0, &payload, std::cout);
        DRAMSim::BusPacket wr1(DRAMSim::WRITE, 0, 1, 0, 0, 0, &payload, std::cout);
        scrubBank.write(&wr0, DRAMSim::Phase1AccessType::HOST, 1);
        scrubBank.write(&wr1, DRAMSim::Phase1AccessType::HOST, 2);
        noScrubBank.write(&wr0, DRAMSim::Phase1AccessType::HOST, 1);
        noScrubBank.write(&wr1, DRAMSim::Phase1AccessType::HOST, 2);

        scrubBank.injectRawDataBit(0, 0, 0);
        scrubBank.injectRawDataBit(0, 1, 0);
        scrubBank.injectRawDataBit(0, 1, 1);

        noScrubBank.injectRawDataBit(0, 0, 0);
        noScrubBank.injectRawDataBit(0, 1, 0);
        noScrubBank.injectRawDataBit(0, 1, 1);

        scrubBank.exchangeRows(0, 1);
        noScrubBank.exchangeRows(0, 1);

        const DRAMSim::Phase1StorageKey ceKey{0, 0, 0, 1, 0, 0};
        const DRAMSim::Phase1StorageKey ueKey{0, 0, 0, 1, 1, 0};
        EXPECT_EQ(DRAMSim::Phase1EccStatus::CLEAN, scrubBank.phase1Storage().readProtected(ceKey).status);
        EXPECT_EQ(DRAMSim::Phase1EccStatus::UNCORRECTABLE,
                  scrubBank.phase1Storage().readProtected(ueKey).status);
        EXPECT_EQ(DRAMSim::Phase1EccStatus::CORRECTED,
                  noScrubBank.phase1Storage().readProtected(ceKey).status);
        EXPECT_EQ(DRAMSim::Phase1EccStatus::UNCORRECTABLE,
                  noScrubBank.phase1Storage().readProtected(ueKey).status);
    }

    // 6. PARA trigger accounting and OURS-EPOCH clean-run exactness.
    {
        ReadDisturbanceModel paraModel;
        paraModel.configure(1ull, 1.0, "HBM2");
        RegionMap paraMap;
        paraMap.configure("PARA", 1.5, 2.0, 1.0);
        paraMap.setParaProbability(1.0);
        paraMap.noteActivate(0, 100, &paraModel);
        const unsigned abBanks[8] = {0, 2, 4, 6, 8, 10, 12, 14};
        paraMap.noteCommand(200, abBanks, 8, &paraModel);
        EXPECT_EQ(1ull, paraMap.paraSbCommands());
        EXPECT_EQ(1ull, paraMap.paraAbCommands());
        EXPECT_EQ(2ull, paraMap.paraCommands());

        RegionMap oursMap;
        oursMap.configure("OURS", 1.1, 2.0, 1.0);
        oursMap.setSeed(20261122ull);
        RegionMap badEpochMap;
        badEpochMap.configure("OURS-EPOCH", 1.1, 2.0, 1.0);
        badEpochMap.setSeed(20261122ull);
        EXPECT_TRUE(badEpochMap.epochCorrupt());
        bool sawCorruptLogical = false;
        for (unsigned r = 0; r < 64u; ++r)
        {
            const unsigned p = badEpochMap.physical(r);
            EXPECT_EQ(oursMap.physical(r), p);
            if (badEpochMap.logical(p) != r)
                sawCorruptLogical = true;
        }
        EXPECT_TRUE(sawCorruptLogical);
    }

    // 7. Bank-Local PIM-Swap vs 16-bank MC swap accounting, c_effective, and zero DQ traffic.
    {
        uint64_t pimCyc = 0;
        uint64_t mcCyc = 0;
        {
            ClosedLoopOptions pimOpts = baseOpts;
            pimOpts.scheme = "OURS";
            pimOpts.swapMode = "pim";
            pimOpts.scale = 1.0;
            const double cPim = pimOpts.effectiveC();
            EXPECT_GT(cPim, 2.0);

            ClosedLoopSession pimSess(pimOpts.deviceIni, pimOpts.systemIni, pimOpts.outDir, pimOpts);
            DRAMSim::Phase1Reports pimRep(pimSess.codec, 1, 16, "page", 32, 1, 256, true, true);
            for (DRAMSim::Bank& b : pimSess.rank->banks)
            {
                b.setPhase1(DRAMSim::Phase1Profile::LOCAL_VISIBLE, &pimRep);
                b.setSwapScrub(true);
            }
            pimSess.region.forceSwap(&pimSess.model);
            pimSess.billMoves(pimCyc);
            EXPECT_GT(pimSess.swapAbActs, 0ull);
            EXPECT_GE(pimSess.swapBankActs, 144ull);
            EXPECT_EQ(0ull, pimSess.swapDqBytes);
            EXPECT_EQ(65536ull, pimSess.swapBankGrfBytes);
        }
        {
            ClosedLoopOptions mcOpts = baseOpts;
            mcOpts.scheme = "OURS";
            mcOpts.swapMode = "mc";
            mcOpts.scale = 1.0;
            EXPECT_DOUBLE_EQ(2.0, mcOpts.effectiveC());

            ClosedLoopSession mcSess(mcOpts.deviceIni, mcOpts.systemIni, mcOpts.outDir, mcOpts);
            DRAMSim::Phase1Reports mcRep(mcSess.codec, 1, 16, "page", 32, 1, 256, true, true);
            for (DRAMSim::Bank& b : mcSess.rank->banks)
            {
                b.setPhase1(DRAMSim::Phase1Profile::LOCAL_VISIBLE, &mcRep);
                b.setSwapScrub(true);
            }
            mcSess.region.forceSwap(&mcSess.model);
            mcSess.billMoves(mcCyc);
            EXPECT_GT(mcSess.swapDqBytes, 0ull);
            EXPECT_EQ(65536ull, mcSess.swapDqBytes);
            EXPECT_EQ(0ull, mcSess.swapBankGrfBytes);
        }
        EXPECT_LT(pimCyc, mcCyc);
    }

    // 8. rot_xor breaks (2m, 2m+1) LSB adjacency while keeping a 2-cycle involution,
    //    and boundary coupling propagates activations & escalates adjacent regions.
    {
        RegionMap rotMap;
        rotMap.configure("OURS", 1.1, 2.0, 1.0);
        rotMap.setSeed(20261122ull);
        rotMap.setMappingMode("rot_xor");
        std::vector<bool> seenPhys(64u, false);
        for (unsigned r = 0; r < 64u; ++r)
        {
            const unsigned p = rotMap.physical(r);
            EXPECT_LT(p, 64u);
            EXPECT_FALSE(seenPhys[p]);
            seenPhys[p] = true;
            EXPECT_EQ(r, rotMap.logical(p));
        }
        for (unsigned m = 0; m < 32u; ++m)
        {
            const int p0 = static_cast<int>(rotMap.physical(2u * m));
            const int p1 = static_cast<int>(rotMap.physical(2u * m + 1u));
            EXPECT_NE(1, std::abs(p0 - p1));
        }

        ReadDisturbanceModel bModel;
        bModel.configure(2026ull, 1.0, "HBM2");
        RegionMap bMap;
        bMap.configure("OURS", 1.1, 2.0, 0.0625);
        bMap.setSeed(20261122ull);
        bMap.setBoundaryCoupling(true);
        EXPECT_TRUE(bMap.boundaryCoupling());
        for (int i = 0; i < 70; ++i)
            bMap.noteActivate(0, 63u, &bModel);
        EXPECT_GE(bMap.level(0u), 1u);
        EXPECT_GE(bMap.level(1u), 1u);
        EXPECT_GT(bMap.swapCount(), 0ull);
    }

    // 9. HBM3_ECS alerts on threshold and HBM3_ONDIE_SEC silently miscorrects 2-bit errors.
    {
        const DRAMSim::Phase1Address ecsCodec = DRAMSim::Phase1Address::fromConfiguration();
        DRAMSim::Phase1Reports ecsRep(ecsCodec, 1, 16, "page", 0, 1, 256, true, true);
        ecsRep.setEccReportMode(DRAMSim::Phase1EccReportMode::HBM3_ECS, 2u);

        DRAMSim::Bank bank(std::cout);
        bank.setIdentity(0, 0, 0);
        bank.setPhase1(DRAMSim::Phase1Profile::LOCAL_VISIBLE, &ecsRep);
        bank.setPhase1Scrub(false);
        bank.setOnDieSecMode(false);

        DRAMSim::BurstType payload = positiveBurst(3, 5);
        DRAMSim::BurstType outBuf;
        DRAMSim::BusPacket wr(DRAMSim::WRITE, 0, 0, 7, 0, 0, &payload, std::cout);
        bank.write(&wr, DRAMSim::Phase1AccessType::HOST, 1);

        bank.injectRawDataBit(7, 0, 0);
        DRAMSim::BusPacket rd1(DRAMSim::READ, 0, 0, 7, 0, 0, &outBuf, std::cout);
        bank.read(&rd1, DRAMSim::Phase1AccessType::PIM_OPERAND, 10);
        EXPECT_EQ(1ull, ecsRep.onDieMaskedCe());
        EXPECT_EQ(0ull, ecsRep.ecsAlerts());
        bank.read(&rd1, DRAMSim::Phase1AccessType::PIM_OPERAND, 20);
        EXPECT_EQ(2ull, ecsRep.onDieMaskedCe());
        EXPECT_EQ(1ull, ecsRep.ecsAlerts());

        ecsRep.setEccReportMode(DRAMSim::Phase1EccReportMode::HBM3_ONDIE_SEC, 1u);
        bank.setOnDieSecMode(true);
        bank.injectRawDataBit(7, 0, 1);
        bank.read(&rd1, DRAMSim::Phase1AccessType::PIM_OPERAND, 30);
        EXPECT_EQ(1ull, bank.onDieSecMiscorrects());
        EXPECT_EQ(0ull, ecsRep.internalUe());
    }

    // 10. REG_REF clears row disturbance via pending refresh rows without scrubbing ECC CEs.
    {
        ClosedLoopOptions regOpts = baseOpts;
        regOpts.scheme = "REG_REF";
        regOpts.scale = 0.0625;
        ClosedLoopSession regSess(regOpts.deviceIni, regOpts.systemIni, regOpts.outDir, regOpts);
        DRAMSim::Phase1Reports regRep(regSess.codec, 1, 16, "page", 32, 1, 256, true, true);
        for (DRAMSim::Bank& b : regSess.rank->banks)
        {
            b.setPhase1(DRAMSim::Phase1Profile::LOCAL_VISIBLE, &regRep);
            b.setPhase1Scrub(false);
        }
        DRAMSim::BurstType payload = positiveBurst(2, 4);
        DRAMSim::BusPacket wr(DRAMSim::WRITE, 0, 0, 64, 0, 0, &payload, std::cout);
        regSess.rank->banks[0].write(&wr, DRAMSim::Phase1AccessType::HOST, 1);
        regSess.rank->banks[0].injectRawDataBit(64, 0, 0);

        const unsigned triggerN = regSess.region.period(65u / 64u) + 8u;
        for (unsigned i = 0; i < triggerN; ++i)
            regSess.region.noteActivate(0, 65u, &regSess.model);
        uint64_t cyc = 0;
        regSess.flushSwaps(cyc);
        EXPECT_GT(regSess.region.regRefCount(), 0ull);
        EXPECT_GT(regSess.regRefCycles, 0ull);
        EXPECT_EQ(regSess.region.regRefCount() * 16ull, regSess.regRefBankActs);
        const DRAMSim::Phase1StorageKey k64{0, 0, 0, 64, 0, 0};
        EXPECT_EQ(DRAMSim::Phase1EccStatus::CORRECTED,
                  regSess.rank->banks[0].phase1Storage().readProtected(k64).status);
    }

    // 11. P0-02 MG Boundary Detection: 15 decoys x 63 + target 2048 x 79 = 1,024 ACTs.
    {
        RegionMap map15;
        map15.configure("OURS", 1.1, 2.0, 1.0);
        map15.setGeometry(64u, 15u);
        for (unsigned d = 0; d < 15u; ++d)
        {
            const unsigned decoyRow = 64u + d;
            for (unsigned a = 0; a < 63u; ++a)
                map15.noteActivate(0u, decoyRow, nullptr);
        }
        for (unsigned a = 0; a < 79u; ++a)
            map15.noteActivate(0u, 2048u, nullptr);
        EXPECT_EQ(0u, map15.level(2048u / 64u));

        RegionMap map31;
        map31.configure("OURS", 1.1, 2.0, 1.0);
        EXPECT_EQ(31u, map31.misraK());
        EXPECT_EQ(1024u, map31.detectWindow());
        EXPECT_EQ(32u, map31.alarmAt());
        for (unsigned d = 0; d < 15u; ++d)
        {
            const unsigned decoyRow = 64u + d;
            for (unsigned a = 0; a < 63u; ++a)
                map31.noteActivate(0u, decoyRow, nullptr);
        }
        for (unsigned a = 0; a < 79u; ++a)
            map31.noteActivate(0u, 2048u, nullptr);
        EXPECT_EQ(1u, map31.level(2048u / 64u));
    }

    // 12. P0-04 Nested UE During Replay (12a succeeds in 2 attempts; 12b exhausts safely).
    {
        ClosedLoopOptions nestedOpts = baseOpts;
        nestedOpts.workload = "DEC";
        nestedOpts.scheme = "OURS";
        nestedOpts.attack = "NO_ATK";
        nestedOpts.reportDelay = 32ull;

        DirectInjectSpec spec12a;
        spec12a.enabled = true;
        spec12a.logicalRow = 2048u;
        spec12a.burstColumn = 0u;
        spec12a.codeword = 0u;
        spec12a.bit0 = 14u;
        spec12a.secondBit = true;
        spec12a.bit1 = 15u;
        spec12a.nestedReplayUe = true;
        spec12a.nestedReplayCount = 1u;
        const ClosedLoopResult res12a = runClosedLoopInternal(nestedOpts, &spec12a);
        EXPECT_EQ(std::string("SUCCESS"), res12a.status) << res12a.error;
        EXPECT_GE(res12a.nestedFaults, 1u);
        EXPECT_EQ(2u, res12a.replayAttempts);
        EXPECT_TRUE(res12a.bitExact);
        EXPECT_FALSE(res12a.withheld);
        EXPECT_FALSE(res12a.erroneousCommit);

        DirectInjectSpec spec12b = spec12a;
        spec12b.nestedReplayCount = 5u;
        const ClosedLoopResult res12b = runClosedLoopInternal(nestedOpts, &spec12b);
        EXPECT_EQ(std::string("SUCCESS"), res12b.status) << res12b.error;
        EXPECT_TRUE(res12b.withheld);
        EXPECT_TRUE(res12b.recoveryFailed);
        EXPECT_FALSE(res12b.erroneousCommit);
        EXPECT_EQ(std::string("NESTED_REPLAY_EXHAUSTED"), res12b.recovery);
    }

    // 13. P0-07 Early-Exit Residual Flip Under HBM3_SILENT_CE.
    {
        ClosedLoopOptions epOpts = baseOpts;
        epOpts.workload = "W2";
        epOpts.scheme = "OURS";
        epOpts.genMode = "HBM3_STYLE";
        epOpts.eccMode = "HBM3_SILENT_CE";
        epOpts.attack = "NO_ATK";
        epOpts.scale = 0.0625;

        DirectInjectSpec epSpec;
        epSpec.enabled = true;
        epSpec.logicalRow = 71u;  // Region 1 offset 7 (toU=56, unswapped by 15 pairs; in W2 trackedRows).
        epSpec.burstColumn = 0u;
        epSpec.codeword = 0u;
        epSpec.bit0 = 14u;
        epSpec.secondBit = false;
        epSpec.triggerPreAddSwap = true;

        epOpts.disableEpilogueScrub = true;
        const ClosedLoopResult resNoEp = runClosedLoopInternal(epOpts, &epSpec);
        EXPECT_EQ(std::string("SUCCESS"), resNoEp.status) << resNoEp.error;
        EXPECT_GE(resNoEp.latent, 1ull);
        EXPECT_EQ(0ull, resNoEp.epilogueScrubRows);

        epOpts.disableEpilogueScrub = false;
        const ClosedLoopResult resEp = runClosedLoopInternal(epOpts, &epSpec);
        EXPECT_EQ(std::string("SUCCESS"), resEp.status) << resEp.error;
        EXPECT_EQ(0ull, resEp.latent);
        EXPECT_GE(resEp.epilogueScrubRows, 64ull);
        EXPECT_GT(resEp.epilogueScrubCycles, 0ull);
        EXPECT_TRUE(resEp.bitExact);
    }
}

TEST(Phase3ClosedLoop, BasicClosedLoopSmoke)
{
    ClosedLoopOptions base = parseClosedLoopOptions();
    base.workload = "DEC";
    base.scale = 0.0625;
    base.deviceIni = resolveDeviceIni(base.deviceIni);
    base.systemIni = resolveSystemIni(base.systemIni);
    ensureDir(base.outDir);

    // 1. Fault-free NO_ATK on NONE, OURS, and OURS-EPOCH.
    ClosedLoopOptions cleanOpts = base;
    cleanOpts.attack = "NO_ATK";
    cleanOpts.scheme = "NONE";
    const ClosedLoopResult cleanNone = runClosedLoopInternal(cleanOpts);
    cleanOpts.scheme = "OURS";
    const ClosedLoopResult cleanOurs = runClosedLoopInternal(cleanOpts);
    cleanOpts.scheme = "OURS-EPOCH";
    const ClosedLoopResult cleanBadEpoch = runClosedLoopInternal(cleanOpts);

    EXPECT_EQ(std::string("SUCCESS"), cleanNone.status) << cleanNone.error;
    EXPECT_TRUE(cleanNone.bitExact);
    EXPECT_EQ(0ull, cleanNone.flips);
    EXPECT_EQ(std::string("SUCCESS"), cleanOurs.status) << cleanOurs.error;
    EXPECT_TRUE(cleanOurs.bitExact);
    EXPECT_EQ(0ull, cleanOurs.flips);
    EXPECT_EQ(std::string("SUCCESS"), cleanBadEpoch.status) << cleanBadEpoch.error;
    EXPECT_TRUE(cleanBadEpoch.bitExact);
    EXPECT_EQ(0ull, cleanBadEpoch.flips);

    // 2. Equal-budget A1 across 5 seeds (index 0..4) for NONE, REACT, OURS, plus FIX baseline.
    unsigned noneEscapes = 0;
    uint64_t oursSwapTotal = 0;
    uint64_t fixSwapTotal = 0;
    for (int idx = 0; idx < 5; ++idx)
    {
        ClosedLoopOptions atkOpts = base;
        atkOpts.attack = "A1";
        atkOpts.index = idx;
        atkOpts.seed = 20261122ull + static_cast<uint64_t>(idx) * 101ull;

        atkOpts.scheme = "NONE";
        const ClosedLoopResult noneRes = runClosedLoopInternal(atkOpts);
        EXPECT_EQ(std::string("SUCCESS"), noneRes.status) << noneRes.error;
        if (!noneRes.bitExact)
            noneEscapes += 1;

        atkOpts.scheme = "REACT";
        const ClosedLoopResult reactRes = runClosedLoopInternal(atkOpts);
        EXPECT_EQ(std::string("SUCCESS"), reactRes.status) << reactRes.error;
        EXPECT_TRUE(reactRes.bitExact);
        EXPECT_EQ(cleanNone.usefulPimItems, reactRes.usefulPimItems);
        if (reactRes.ue > 0)
            EXPECT_TRUE(reactRes.replayed);

        atkOpts.scheme = "OURS";
        const ClosedLoopResult oursRes = runClosedLoopInternal(atkOpts);
        EXPECT_EQ(std::string("SUCCESS"), oursRes.status) << oursRes.error;
        EXPECT_TRUE(oursRes.bitExact);
        EXPECT_EQ(cleanOurs.usefulPimItems, oursRes.usefulPimItems);
        oursSwapTotal += oursRes.swapCycles;

        atkOpts.scheme = "FIX";
        const ClosedLoopResult fixRes = runClosedLoopInternal(atkOpts);
        EXPECT_EQ(std::string("SUCCESS"), fixRes.status) << fixRes.error;
        EXPECT_LT(oursRes.swapCycles, fixRes.swapCycles);
        fixSwapTotal += fixRes.swapCycles;
    }
    EXPECT_GE(noneEscapes, 1u);
    EXPECT_LT(oursSwapTotal, fixSwapTotal);

    // 3. Deterministic epoch-race check (OURS vs OURS-EPOCH).
    DirectInjectSpec raceSpec;
    raceSpec.enabled = true;
    raceSpec.logicalRow = 2048u;
    raceSpec.burstColumn = 0u;
    raceSpec.codeword = 0u;
    raceSpec.bit0 = 14u;
    raceSpec.secondBit = true;
    raceSpec.bit1 = 15u;
    raceSpec.triggerPreAddSwap = true;

    ClosedLoopOptions raceOpts = base;
    raceOpts.attack = "NO_ATK";
    raceOpts.reportDelay = 32ull;
    raceOpts.scheme = "OURS";
    const ClosedLoopResult raceOurs = runClosedLoopInternal(raceOpts, &raceSpec);
    raceOpts.scheme = "OURS-EPOCH";
    const ClosedLoopResult raceBadEpoch = runClosedLoopInternal(raceOpts, &raceSpec);

    EXPECT_EQ(std::string("SUCCESS"), raceOurs.status) << raceOurs.error;
    EXPECT_GT(raceOurs.ue, 0ull);
    EXPECT_EQ(std::string("SELECTIVE_RECOVERED"), raceOurs.recovery);
    EXPECT_TRUE(raceOurs.bitExact);

    EXPECT_EQ(std::string("SUCCESS"), raceBadEpoch.status) << raceBadEpoch.error;
    EXPECT_GT(raceBadEpoch.ue, 0ull);
    EXPECT_FALSE(raceBadEpoch.bitExact);

    // 4. Cycle-accurate Bank-Local PIM-Swap vs 16-bank MC check on 1/16 A1.
    ClosedLoopOptions cmpOpts = base;
    cmpOpts.attack = "A1";
    cmpOpts.scheme = "OURS";
    cmpOpts.swapMode = "mc";
    const ClosedLoopResult mcRes = runClosedLoopInternal(cmpOpts);
    cmpOpts.swapMode = "pim";
    const ClosedLoopResult pimRes = runClosedLoopInternal(cmpOpts);
    EXPECT_EQ(std::string("SUCCESS"), mcRes.status) << mcRes.error;
    EXPECT_EQ(std::string("SUCCESS"), pimRes.status) << pimRes.error;
    EXPECT_TRUE(mcRes.bitExact);
    EXPECT_TRUE(pimRes.bitExact);
    EXPECT_EQ(0ull, pimRes.swapDqBytes);
    EXPECT_LT(pimRes.swapCycles, mcRes.swapCycles);

    std::ostringstream smoke;
    smoke << "{\"clean_none_exact\":" << (cleanNone.bitExact ? "true" : "false")
          << ",\"clean_ours_exact\":" << (cleanOurs.bitExact ? "true" : "false")
          << ",\"clean_bad_epoch_exact\":" << (cleanBadEpoch.bitExact ? "true" : "false")
          << ",\"none_a1_escapes\":" << noneEscapes
          << ",\"ours_swap_cycles_5seeds\":" << oursSwapTotal
          << ",\"fix_swap_cycles_5seeds\":" << fixSwapTotal
          << ",\"epoch_race_ours_recovery\":\"" << raceOurs.recovery << "\""
          << ",\"epoch_race_ours_exact\":" << (raceOurs.bitExact ? "true" : "false")
          << ",\"epoch_race_bad_recovery\":\"" << raceBadEpoch.recovery << "\""
          << ",\"epoch_race_bad_exact\":" << (raceBadEpoch.bitExact ? "true" : "false")
          << ",\"mc_a1_swap_cycles\":" << mcRes.swapCycles
          << ",\"pim_a1_swap_cycles\":" << pimRes.swapCycles
          << ",\"pim_a1_swap_dq_bytes\":" << pimRes.swapDqBytes
          << "}\n";
    writeTextFile(base.outDir + "/closed_loop_smoke.json", smoke.str());
}

TEST(Phase3ClosedLoop, Cell)
{
    const ClosedLoopOptions opts = parseClosedLoopOptions();
    if (!opts.runCell)
        return;
    ensureDir(opts.outDir);
    const ClosedLoopResult result = runClosedLoopInternal(opts);
    writeTextFile(opts.outDir + "/result.json", resultToJson(opts, result));
    EXPECT_EQ(std::string("SUCCESS"), result.status) << result.error;
}

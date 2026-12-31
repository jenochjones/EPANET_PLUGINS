/*
 ******************************************************************************
 Project:      OWA EPANET
 Version:      2.2
 Module:       main.c
 Description:  main stub for a command line executable version of EPANET
 Authors:      see AUTHORS
 Copyright:    see AUTHORS
 License:      see LICENSE
 Last Updated: 12/07/2018

 Python plugins: when any --plugin* option is present (and the build was
 configured with EPANET_ENABLE_PYTHON_PLUGINS, the default), the run is
 handed to the Python plugin host in SRC_engines/python/epanet_plugins,
 which drives the toolkit stepwise and calls plugin hooks.  Without plugin
 options this program behaves exactly as it always has.  See
 SRC_engines/python/README.md for the plugin authoring guide.
 ******************************************************************************
*/

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "epanet2.h"

#ifdef EPANET_PYTHON_PLUGINS
#if defined(_WIN32)
#include <process.h>
#include <windows.h>
#define PATH_SEP '\\'
#define PATH_LIST_SEP ";"
#else
#include <errno.h>
#include <spawn.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#define PATH_SEP '/'
#define PATH_LIST_SEP ":"
extern char **environ;
#endif
#if defined(__APPLE__)
#include <mach-o/dyld.h>
#include <limits.h>
#endif
#endif /* EPANET_PYTHON_PLUGINS */

void  writeConsole(char *s)
{
    fprintf(stdout, "\r%s", s);
    fflush(stdout);
}

static void printUsage(const char *progname)
{
    printf(
    "\nUsage:\n %s <input_filename> <report_filename> [<binary_filename>]"
    " [plugin options]\n"
    "\nPython plugin options:\n"
    "  --plugin FILE.py            load a Python plugin (repeatable)\n"
    "  --plugin-dir DIR            load every *.py plugin in DIR (repeatable)\n"
    "  --plugin-module MODULE      load an importable plugin module (repeatable)\n"
    "  --entry-points              load 'epanet.plugins' entry-point plugins\n"
    "  --plugin-config P.K=V       set plugin P's config K to V (repeatable)\n"
    "  --plugin-config-file FILE   JSON plugin configuration file\n"
    "  --plugin-error-policy MODE  fail (default) or continue\n"
    "  --skip-quality              run hydraulics only (plugin runs)\n"
    "  --skip-report               do not write the report (plugin runs)\n"
    "  --library PATH              EPANET shared library for the plugin host\n"
    "\nEnvironment: EPANET_PYTHON (interpreter), EPANET_PLUGIN_PYTHONPATH\n"
    "(directory containing the epanet_plugins package), EPANET_LIBRARY.\n",
    progname);
}

/* Options that take a value and are forwarded to the plugin host. */
static int isPluginValueOption(const char *arg)
{
    static const char *options[] = {
        "--plugin", "--plugin-dir", "--plugin-module", "--plugin-config",
        "--plugin-config-file", "--plugin-error-policy", "--library", NULL
    };
    int i;
    for (i = 0; options[i] != NULL; i++)
        if (strcmp(arg, options[i]) == 0) return 1;
    return 0;
}

/* Options without a value that are forwarded to the plugin host. */
static int isPluginFlagOption(const char *arg)
{
    return strcmp(arg, "--entry-points") == 0
        || strcmp(arg, "--skip-quality") == 0
        || strcmp(arg, "--skip-report") == 0;
}

#ifdef EPANET_PYTHON_PLUGINS

#define MAX_PATH_LEN 4096

static int fileExists(const char *path)
{
#if defined(_WIN32)
    DWORD attrs = GetFileAttributesA(path);
    return attrs != INVALID_FILE_ATTRIBUTES
        && !(attrs & FILE_ATTRIBUTE_DIRECTORY);
#else
    struct stat st;
    return stat(path, &st) == 0 && S_ISREG(st.st_mode);
#endif
}

/* Directory containing this executable, or "" if it cannot be determined. */
static void executableDir(const char *argv0, char *out, size_t outSize)
{
    char path[MAX_PATH_LEN] = "";
    char *slash;

#if defined(_WIN32)
    if (GetModuleFileNameA(NULL, path, sizeof(path)) == 0) path[0] = '\0';
#elif defined(__APPLE__)
    uint32_t size = sizeof(path);
    if (_NSGetExecutablePath(path, &size) != 0) path[0] = '\0';
#elif defined(__linux__)
    ssize_t len = readlink("/proc/self/exe", path, sizeof(path) - 1);
    if (len > 0) path[len] = '\0';
#endif
    if (path[0] == '\0' && argv0 != NULL)
        strncpy(path, argv0, sizeof(path) - 1);

    slash = strrchr(path, PATH_SEP);
#if defined(_WIN32)
    {
        char *fwd = strrchr(path, '/');
        if (fwd != NULL && (slash == NULL || fwd > slash)) slash = fwd;
    }
#endif
    if (slash == NULL)
    {
        snprintf(out, outSize, ".");
        return;
    }
    *slash = '\0';
    snprintf(out, outSize, "%s", path[0] ? path : ".");
}

/*
** Find the directory containing the epanet_plugins package, relative to
** this executable: an installed tree (bin/../share/epanet/python), a build
** tree (build/src/run/../../../python), or beside the executable.
** Returns 1 and fills `out` when found.
*/
static int findPluginHostDir(const char *exeDir, char *out, size_t outSize)
{
    static const char *relative[] = {
        "..%cshare%cepanet%cpython",
        "..%c..%c..%cpython",
        "python",
        "..%cpython",
        NULL
    };
    char candidate[MAX_PATH_LEN * 2];
    char probe[MAX_PATH_LEN * 2];
    int i;

    for (i = 0; relative[i] != NULL; i++)
    {
        char rel[256];
        snprintf(rel, sizeof(rel), relative[i],
                 PATH_SEP, PATH_SEP, PATH_SEP);
        snprintf(candidate, sizeof(candidate), "%s%c%s",
                 exeDir, PATH_SEP, rel);
        if (snprintf(probe, sizeof(probe),
                     "%s%cepanet_plugins%c__main__.py",
                     candidate, PATH_SEP, PATH_SEP) >= (int)sizeof(probe))
            continue;
        if (fileExists(probe)
            && snprintf(out, outSize, "%s", candidate) < (int)outSize)
            return 1;
    }
    return 0;
}

/* Find the EPANET shared library near this executable, if present. */
static int findLibrary(const char *exeDir, char *out, size_t outSize)
{
#if defined(_WIN32)
    static const char *names[] = {"epanet2.dll", "libepanet2.dll", NULL};
#elif defined(__APPLE__)
    static const char *names[] = {"libepanet2.dylib", "libepanet2.so", NULL};
#else
    static const char *names[] = {"libepanet2.so", NULL};
#endif
    static const char *relative[] = {
        "", "..%clib", "..%csolver", "..%c..%clib", NULL
    };
    char candidate[MAX_PATH_LEN * 2];
    int i, j;

    for (i = 0; relative[i] != NULL; i++)
    {
        char rel[256];
        snprintf(rel, sizeof(rel), relative[i], PATH_SEP, PATH_SEP);
        for (j = 0; names[j] != NULL; j++)
        {
            if (rel[0] == '\0')
                snprintf(candidate, sizeof(candidate), "%s%c%s",
                         exeDir, PATH_SEP, names[j]);
            else
                snprintf(candidate, sizeof(candidate), "%s%c%s%c%s",
                         exeDir, PATH_SEP, rel, PATH_SEP, names[j]);
            if (fileExists(candidate)
                && snprintf(out, outSize, "%s", candidate) < (int)outSize)
                return 1;
        }
    }
    return 0;
}

static void setEnvVar(const char *name, const char *value)
{
#if defined(_WIN32)
    _putenv_s(name, value);
#else
    setenv(name, value, 1);
#endif
}

#if defined(_WIN32)
/*
** Quote one argument for _spawnvp, which joins argv into a command line
** without quoting.  Without this, paths containing spaces (the default
** install folder is under "Program Files") split into several arguments.
** Follows the Microsoft C runtime command-line parsing rules.
*/
static char *quoteArgWindows(const char *arg)
{
    size_t len = strlen(arg);
    size_t i, j, backslashes;
    char *quoted;

    if (len > 0 && strpbrk(arg, " \t\"") == NULL)
    {
        quoted = malloc(len + 1);
        if (quoted != NULL) strcpy(quoted, arg);
        return quoted;
    }
    quoted = malloc(len * 2 + 3);
    if (quoted == NULL) return NULL;
    j = 0;
    quoted[j++] = '"';
    backslashes = 0;
    for (i = 0; i < len; i++)
    {
        if (arg[i] == '\\')
        {
            backslashes++;
        }
        else if (arg[i] == '"')
        {
            /* Double the backslashes, then escape the quote itself. */
            size_t k;
            for (k = 0; k < backslashes * 2 + 1; k++) quoted[j++] = '\\';
            quoted[j++] = '"';
            backslashes = 0;
        }
        else
        {
            size_t k;
            for (k = 0; k < backslashes; k++) quoted[j++] = '\\';
            backslashes = 0;
            quoted[j++] = arg[i];
        }
    }
    {
        size_t k;
        for (k = 0; k < backslashes * 2; k++) quoted[j++] = '\\';
    }
    quoted[j++] = '"';
    quoted[j] = '\0';
    return quoted;
}
#endif

/*
** Run the simulation through the Python plugin host:
**   <python> -m epanet_plugins run <inp> <rpt> [<bin>] <plugin options...>
** Returns the host's exit code.
*/
static int runWithPlugins(const char *argv0, char *files[], int nFiles,
                          char *pluginArgs[], int nPluginArgs)
{
    char exeDir[MAX_PATH_LEN];
    char hostDir[MAX_PATH_LEN] = "";
    char library[MAX_PATH_LEN] = "";
    const char *python;
    const char *envHostDir;
    char **childArgv;
    int i, n = 0, status;

    executableDir(argv0, exeDir, sizeof(exeDir));

    /* Make the epanet_plugins package importable. */
    envHostDir = getenv("EPANET_PLUGIN_PYTHONPATH");
    if (envHostDir != NULL && envHostDir[0] != '\0')
        snprintf(hostDir, sizeof(hostDir), "%s", envHostDir);
    else if (!findPluginHostDir(exeDir, hostDir, sizeof(hostDir)))
        fprintf(stderr,
            "note: epanet_plugins package not found next to %s; "
            "relying on PYTHONPATH / an installed package.\n", argv0);
    if (hostDir[0] != '\0')
    {
        const char *oldPath = getenv("PYTHONPATH");
        char newPath[MAX_PATH_LEN * 2];
        if (oldPath != NULL && oldPath[0] != '\0')
            snprintf(newPath, sizeof(newPath), "%s%s%s",
                     hostDir, PATH_LIST_SEP, oldPath);
        else
            snprintf(newPath, sizeof(newPath), "%s", hostDir);
        setEnvVar("PYTHONPATH", newPath);
    }

    /* Point the host at this build's shared library unless overridden. */
    if (getenv("EPANET_LIBRARY") == NULL
        && findLibrary(exeDir, library, sizeof(library)))
        setEnvVar("EPANET_LIBRARY", library);

    python = getenv("EPANET_PYTHON");
    if (python == NULL || python[0] == '\0')
    {
        /* Prefer a Python bundled with the installation (the Windows
           installer ships one in ..\python), then fall back to PATH. */
        static char bundledPython[MAX_PATH_LEN * 2];
#if defined(_WIN32)
        const char *pythonName = "python.exe";
#else
        const char *pythonName = "python3";
#endif
        snprintf(bundledPython, sizeof(bundledPython),
                 "%s%c..%cpython%c%s",
                 exeDir, PATH_SEP, PATH_SEP, PATH_SEP, pythonName);
        if (fileExists(bundledPython))
            python = bundledPython;
        else
        {
            snprintf(bundledPython, sizeof(bundledPython),
                     "%s%cpython%c%s", exeDir, PATH_SEP, PATH_SEP, pythonName);
            if (fileExists(bundledPython))
                python = bundledPython;
            else
#if defined(_WIN32)
                python = "python";
#else
                python = "python3";
#endif
        }
    }

    childArgv = malloc(sizeof(char *) * (nFiles + nPluginArgs + 5));
    if (childArgv == NULL) return 1;
    childArgv[n++] = (char *)python;
    childArgv[n++] = "-m";
    childArgv[n++] = "epanet_plugins";
    childArgv[n++] = "run";
    for (i = 0; i < nFiles; i++) childArgv[n++] = files[i];
    for (i = 0; i < nPluginArgs; i++) childArgv[n++] = pluginArgs[i];
    childArgv[n] = NULL;

    fflush(stdout);
#if defined(_WIN32)
    {
        char **quotedArgv = malloc(sizeof(char *) * (n + 1));
        int q;
        if (quotedArgv == NULL)
        {
            free(childArgv);
            return 1;
        }
        for (q = 0; q < n; q++) quotedArgv[q] = quoteArgWindows(childArgv[q]);
        quotedArgv[n] = NULL;
        status = (int)_spawnvp(_P_WAIT, python,
                                (const char * const *)quotedArgv);
        for (q = 0; q < n; q++) free(quotedArgv[q]);
        free(quotedArgv);
    }
    free(childArgv);
    if (status == -1)
    {
        fprintf(stderr,
            "error: could not start Python interpreter '%s' "
            "(set EPANET_PYTHON to its path).\n", python);
        return 1;
    }
    return status;
#else
    {
        pid_t pid;
        int waitStatus;
        if (posix_spawnp(&pid, python, NULL, NULL, childArgv, environ) != 0)
        {
            fprintf(stderr,
                "error: could not start Python interpreter '%s' "
                "(set EPANET_PYTHON to its path).\n", python);
            free(childArgv);
            return 1;
        }
        free(childArgv);
        while (waitpid(pid, &waitStatus, 0) < 0)
        {
            if (errno != EINTR) return 1;
        }
        if (WIFEXITED(waitStatus)) return WEXITSTATUS(waitStatus);
        if (WIFSIGNALED(waitStatus)) return 128 + WTERMSIG(waitStatus);
        return 1;
    }
#endif
}

#endif /* EPANET_PYTHON_PLUGINS */

int  main(int argc, char *argv[])
/*--------------------------------------------------------------
 **  Input:   argc    = number of command line arguments
 **           *argv[] = array of command line arguments
 **  Output:  none
 **  Purpose: main program stub for command line EPANET
 **
 **  Command line for stand-alone operation is:
 **    progname f1  f2  f3 [plugin options]
 **  where progname = name of executable this code was compiled to,
 **  f1 = name of input file,
 **  f2 = name of report file
 **  f3 = name of binary output file (optional).
 **  With any --plugin* option present, the run is handed to the
 **  Python plugin host (see printUsage).
 **--------------------------------------------------------------
 */
{
    char *files[3];
    int  nFiles = 0;
    char **pluginArgs;
    int  nPluginArgs = 0;
    int  i;
    char *f1,*f2,*f3;
    char blank[] = "";
    char errmsg[256] = "";
    int  errcode;
    int  version;
    int  major;
    int  minor;
    int  patch;

    pluginArgs = malloc(sizeof(char *) * (argc > 1 ? argc : 1));
    if (pluginArgs == NULL) return 1;

    for (i = 1; i < argc; i++)
    {
        if (strcmp(argv[i], "-h") == 0 || strcmp(argv[i], "--help") == 0)
        {
            printUsage(argv[0]);
            free(pluginArgs);
            return 0;
        }
        else if (isPluginValueOption(argv[i]))
        {
            if (i + 1 >= argc)
            {
                fprintf(stderr, "error: %s requires a value.\n", argv[i]);
                printUsage(argv[0]);
                free(pluginArgs);
                return 1;
            }
            pluginArgs[nPluginArgs++] = argv[i];
            pluginArgs[nPluginArgs++] = argv[++i];
        }
        else if (isPluginFlagOption(argv[i]))
        {
            pluginArgs[nPluginArgs++] = argv[i];
        }
        else if (argv[i][0] == '-' && argv[i][1] == '-')
        {
            fprintf(stderr, "error: unknown option %s.\n", argv[i]);
            printUsage(argv[0]);
            free(pluginArgs);
            return 1;
        }
        else if (nFiles < 3)
        {
            files[nFiles++] = argv[i];
        }
        else
        {
            fprintf(stderr, "error: unexpected argument %s.\n", argv[i]);
            printUsage(argv[0]);
            free(pluginArgs);
            return 1;
        }
    }

    if (nFiles < 2)
    {
        printUsage(argv[0]);
        free(pluginArgs);
        return nFiles == 0 ? 0 : 1;
    }

    if (nPluginArgs > 0)
    {
#ifdef EPANET_PYTHON_PLUGINS
        errcode = runWithPlugins(argv[0], files, nFiles,
                                 pluginArgs, nPluginArgs);
        free(pluginArgs);
        return errcode;
#else
        fprintf(stderr,
            "error: this build has no Python plugin support "
            "(rebuild with -DEPANET_ENABLE_PYTHON_PLUGINS=ON).\n");
        free(pluginArgs);
        return 1;
#endif
    }
    free(pluginArgs);

    // Get version number and display in Major.Minor.Patch format
    ENgetversion(&version);
    major = version/10000;
    minor = (version%10000)/100;
    patch = version%100;
    printf("\n... Running EPANET Version %d.%d.%d\n", major, minor, patch);

    // Assign pointers to file names
    f1 = files[0];
    f2 = files[1];
    if (nFiles > 2) f3 = files[2];
    else            f3 = blank;

    // Run EPANET
    errcode = ENepanet(f1, f2, f3, &writeConsole);

    // Blank out the last progress message
    printf("\r                                                               ");

    // Check for errors/warnings and report accordingly
    if (errcode == 0)
    {
        printf("\n... EPANET ran successfully.\n");
        return 0;
    }
    else if (errcode < 100)
    {
        printf("\n... EPANET ran with warnings - check the Status Report.\n");
        return 0;
    }
    else
    {
        ENgeterror(errcode, errmsg, 255);
        printf("\n... EPANET failed with %s.\n", errmsg);
        return 100;
    }
}

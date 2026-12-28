"""Packaged entry point, updater helper and offline startup diagnostics."""
import sys
from retro_trans import __version__
from retro_trans.catalog import atomic_json, load_catalog
from retro_trans.core import GitHubClient, engine_context
from retro_trans.gui import Application, main
from retro_trans.updater import helper_main, maybe_install_pending
from retro_trans.z3_saves import GUIDE
from retro_trans import chd, rvz
from retro_trans import mx_converter, mx_crypto


def diagnose(path):
    app = None
    report = {"ok": False, "version": __version__, "stage": "native interface"}
    try:
        report['stage'] = 'HTTPS verifier'
        from retro_trans.network_check import tls_details
        report['tls'] = tls_details(GitHubClient())
        report['stage'] = 'native interface'
        app = Application(startup=False, visible=False)
        app.update_idletasks()
        app.vita_game.set('Vita3K PKG')
        license_controls = app.tabs[3].grid_slaves(row=2)
        if not hasattr(app, 'auto_vita_license') or not license_controls or not all(widget.grid_info() for widget in license_controls):
            raise RuntimeError('Local PKG rebuilding requires a matching-license input.')
        app.vita_game.set('Hardware rePatch')
        catalog = load_catalog()
        from retro_trans.game_library import read, PATH as LIBRARY_PATH
        library = read(LIBRARY_PATH)
        if not GUIDE.read_text(encoding="utf-8").strip():
            raise RuntimeError("Bundled Z3 save instructions are missing.")
        if not mx_converter.GUIDE.read_text(encoding="utf-8").strip():
            raise RuntimeError("Bundled MX save instructions are missing.")
        report['stage'] = 'savedata cryptography'
        if mx_crypto.cmac(bytes.fromhex('2b7e151628aed2a6abf7158809cf4f3c'), b'').hex() != 'bb1d6929e95937287fa37d129b756746':
            raise RuntimeError('Savedata cryptography self-check failed.')
        from retro_trans import vita_pfs
        from retro_trans import dcp
        report['stage'] = 'DCP engine integrity'
        dcp_engine = dcp.engine()
        vita_pfs.constants()
        if vita_pfs.cbc_tail(bytes.fromhex('6bc1bee22e409f96e93d7e117393172a'),
                bytes.fromhex('2b7e151628aed2a6abf7158809cf4f3c'),bytes.fromhex('000102030405060708090a0b0c0d0e0f')).hex() != '7649abac8119b246cee98e9b12e9197d':
            raise RuntimeError('Vita package cryptography self-check failed.')
        import tempfile
        import subprocess
        import json
        report['stage'] = 'DCP engine startup'
        result = subprocess.run([str(dcp_engine)], capture_output=True, timeout=15,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode != 1 or json.loads(result.stdout).get('error') != 'Expected a command and JSON request.':
            raise RuntimeError('Bundled DCP engine did not start correctly. ' + result.stderr.decode('utf-8', errors='replace')[:1000])
        with tempfile.TemporaryDirectory() as cache:
            report['stage'] = 'xdelta engine startup'
            with engine_context(cache=cache) as engine:
                result = subprocess.run([str(engine), "-V"], capture_output=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if result.returncode != 0:
                    raise RuntimeError("Bundled engine did not start.")
            from pathlib import Path
            source = Path(cache) / 'health.iso'
            source.write_bytes(bytes(range(256)) * 64)
            report['stage'] = 'CHD round trip'
            chd.compress_verified(source, Path(cache) / 'health.chd', chd.Disc('dvd', source.stat().st_size))
            if rvz.supported():
                report['stage'] = 'RVZ round trip'
                data = bytearray(1024*1024)
                data[:6] = b'GTEST0'
                data[0x1c:0x20] = bytes.fromhex('c2339f3d')
                source.write_bytes(data)
                rvz.compress_verified(source, Path(cache)/'health.rvz')
        report['stage'] = 'offline music conversion'
        from retro_trans.music_check import check as check_music
        report['music'] = check_music()
        report.update(ok=True, stage='complete', tk=app.tk.call("info", "patchlevel"), title=app.title(),
            window=[app.winfo_width(), app.winfo_height()], patches=len(catalog.edges),
            tabs=[app.notebook.tab(tab, "text") for tab in app.notebook.tabs()], z3_save_converter=True,
            chd_round_trip=True, rvz_round_trip=rvz.supported(), mx_converter='experimental early Hugo intermission', mx_cng_self_check=True,
            mx_crypto_provider={'darwin':'CommonCrypto','linux':'OpenSSL (cryptography)'}.get(sys.platform,'Windows CNG'),
            vita_pkg_profile_engine=True,vita_pkg_crypto_self_check=True,
            whole_pkg_xdelta=False,installed_cpk_patching=True,local_pkg_rebuilding=sys.platform == 'win32',license_required_for_pkg_patching=True,
            dreamcast_dcp=True,dcp_engine_bundled=dcp_engine.is_file(),dcp_engine_started=True,
            automatic_dcp=True,automatic_dcp_profiles=len(catalog.dcp_profiles),
            game_library_games=len(library['games']),vita_library_routes=len(library['vita_releases']))
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        if app:
            app.destroy()
    atomic_json(path, report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    from retro_trans import diagnostics
    import atexit
    diagnostics.start_session()
    atexit.register(diagnostics.close_session)
    previous_excepthook = sys.excepthook
    def log_uncaught(exc_type, exc, tb):
        diagnostics.exception(exc)
        previous_excepthook(exc_type, exc, tb)
    sys.excepthook = log_uncaught
    args = sys.argv[1:]
    if args and args[0] in ('--mx-bgm-replace', '--bgm-replace', '--srw-z-bgm-replace'):
        import argparse
        from retro_trans import mx_bgm, game_bgm
        parser = argparse.ArgumentParser(description='Replace one MX Portable, MX PS2, SRW Z or Z2 music track in a verified new ISO.',
                                         epilog=mx_bgm.UPDATE_WARNING)
        parser.add_argument('source'); parser.add_argument('--audio', required=True)
        parser.add_argument('--track', required=True, type=int); parser.add_argument('--output', required=True)
        parser.add_argument('--loop', choices=('whole', 'none', 'keep'), default='whole')
        options = parser.parse_args(args[1:])
        try:
            with diagnostics.operation('mx_bgm_replace'):
                diagnostics.progress(mx_bgm.UPDATE_WARNING)
                if sys.stderr is not None:
                    print('Warning: '+mx_bgm.UPDATE_WARNING, file=sys.stderr)
                image = game_bgm.inspect(options.source)
                game_bgm.backend(image).replace(options.source, options.track, options.audio, options.output, expected=image,
                    loop=options.loop, progress=lambda message, fraction: diagnostics.progress(message))
        except Exception as exc:
            diagnostics.exception(exc); sys.exit(1)
        sys.exit(0)
    if args and args[0] == '--automatic-binary':
        import argparse
        from pathlib import Path
        from retro_trans.catalog import recognize, apply_plan
        from retro_trans.chd import prepared_source
        from retro_trans.core import output_path, PatchError
        parser=argparse.ArgumentParser(description='Apply a catalog binary patch to an ISO, RVZ or supported CHD.')
        parser.add_argument('source');parser.add_argument('--output',required=True)
        parser.add_argument('--format',choices=('original','rvz','chd'),default='original')
        parser.add_argument('--target',default='Latest')
        options=parser.parse_args(args[1:])
        try:
            output=output_path(options.output,(options.source,))
            progress=lambda message,fraction:diagnostics.progress(message)
            with diagnostics.operation('automatic_binary'):
                catalog=load_catalog()
                # One conversion for identification and patching; CLI arguments
                # explicitly authorize this temporary extraction.
                with prepared_source(options.source,output.parent,progress=progress) as (binary,disc):
                    sources=recognize(binary,catalog)
                    if len(sources)!=1:
                        raise PatchError('Select one exact catalog-recognized original or translated disc.')
                    plan=catalog.plan(sources[0],options.target)
                    apply_plan(binary,output,plan,catalog,progress=progress,
                               rvz_output=options.format=='rvz',chd_output=options.format=='chd')
        except Exception as exc:
            diagnostics.exception(exc);sys.exit(1)
        sys.exit(0)
    if args and args[0] == '--automatic':
        import argparse
        from retro_trans.catalog import recognize
        from retro_trans.dcp_automatic import DcpSource, apply
        parser=argparse.ArgumentParser(description='Apply the matching catalog DCP to a verified original Dreamcast disc set.')
        parser.add_argument('source');parser.add_argument('--output',required=True)
        parser.add_argument('--format',choices=('GDI','CUE/BIN','CHD'),default='GDI')
        parser.add_argument('--target',default='Latest')
        options=parser.parse_args(args[1:])
        try:
            catalog=load_catalog()
            sources=[n for n in recognize(options.source,catalog) if isinstance(n,DcpSource)]
            if len(sources)!=1:raise RuntimeError('Select one recognized original Dreamcast CUE/GDI with all companion tracks.')
            with diagnostics.operation('automatic_dcp'):
                apply(catalog.plan(sources[0],options.target),options.output,format=options.format,
                      progress=lambda message,fraction:diagnostics.progress(message))
        except Exception as exc:
            diagnostics.exception(exc);sys.exit(1)
        sys.exit(0)
    if args and args[0] in ('--vita-pkg','--vita-repatch'):
        hardware = args[0] == '--vita-repatch'
        import argparse
        parser = argparse.ArgumentParser(description='Translate an original Vita PKG using its release profile.')
        parser.add_argument('--package',required=True)
        parser.add_argument('--patch',help='Local ZIP/JSON; omit to download the matching translation automatically.')
        parser.add_argument('--output',required=True)
        parser.add_argument('--license',required=True,help='Matching local game work.bin/.rif; never downloaded.')
        options = parser.parse_args(args[1:])
        if hardware:
            from retro_trans.vita_repatch import apply
        else:
            from retro_trans.vita_translation import apply
        try:
            with diagnostics.operation('vita_repatch' if hardware else 'vita_pkg'):
                progress=lambda message,fraction: diagnostics.progress(message)
                if hardware:
                    apply(options.package,options.output,options.patch,work_bin=options.license,progress=progress)
                else:
                    apply(options.package,options.license,options.output,options.patch,progress=progress)
        except Exception as exc:
            diagnostics.exception(exc)
            sys.exit(1)
        sys.exit(0)
    if len(args) == 2 and args[0] in ("--diagnose", "--health-check"):
        sys.exit(diagnose(args[1]))
    if len(args) == 2 and args[0] == '--network-check':
        from retro_trans.network_check import diagnose_network
        sys.exit(diagnose_network(args[1]))
    if len(args) == 3 and args[0] == "--apply-update":
        sys.exit(helper_main(args[1], args[2]))
    if len(args) == 2 and args[0] == "--updated":
        main(health_report=args[1])
    elif args == ["--skip-update"] or not maybe_install_pending():
        main()

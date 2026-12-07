"""Published entry point for the frozen two-visual, whole-audio AV workflow."""

import sys

import run_whole_audio_batch
import visual_response_recovery


def main():
    # These are the switches used for hd70_whole_av_10_20261206.
    for flag in ('--review-av-english', '--visual-vote-review'):
        if flag not in sys.argv:
            sys.argv.append(flag)
    run_whole_audio_batch.configure_audio()
    visual_response_recovery.configure()
    run_whole_audio_batch.run_batch.main()


if __name__ == '__main__':
    main()

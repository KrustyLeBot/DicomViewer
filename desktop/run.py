import multiprocessing
import sys

if __name__ == "__main__":
    # Must run before any heavy import: worker processes of the frozen exe re-enter here.
    multiprocessing.freeze_support()
    from dicomviewer.app import main
    sys.exit(main())

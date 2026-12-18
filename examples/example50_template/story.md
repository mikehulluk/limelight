# A rig's logs

A test rig writes a log of each run, `raw/logs/run-1.csv`, `run-2.csv` and
so on, and adds rows to the last one as the run goes. The rig's logs are
described once, by a seriessource template, `logs.sstemplate`: which files
are logs (a glob), how to read one, and that a log only grows.

@figure(force)

The build scans the template into the dataset every time it runs, since
which files the glob matches is not something the build can know. The scan
comes out the same while the logs do, and then nothing after it is built
again; add rows to the last log, or a new log, and the figure and the report
are built again from the new scan.

A scan is from scratch. Given `since=True`, the build's scan step reads only
what is new since the last scan, and scans from scratch when a log was
rewritten rather than grown. A follower, which keeps reading a recording as
it grows, is not used in a build: it keeps its own record of what it has
read, which the build's record of what it built cannot see.

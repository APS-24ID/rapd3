# Pictures of crystals travel with the signals

*Agreed with the maintainer on 2026-12-24, with the session's timeline as its page's first view.*

Before each collection the beamline takes a picture of the crystal, writes it on its storage, and adds an entry that names the file. The sender reads the file and sends the picture itself, in a `signal.picture` message on the `signals` stream. The hub keeps its own copy in its database and shows it on the session's timeline and the dataset's page.

- **The path is not trusted.** The sender reads only regular files that are really under the storage root, of 2 MB at most. It and the hub each check that the bytes are a JPEG or PNG.
- **A picture never holds up a signal.** Signals go first. A picture that can't be read is tried five times over about two minutes, then given up. The log says why, and the Infrastructure page counts them.
- **The entry changes nothing of its record.** It may come before, during or after the collection, and for a multipoint record names a point that has not started.
- **A picture is matched to its dataset when it is read**, by beamline, record id and point. So the order they arrive in does not matter, and a repeat changes nothing.
- **Who sees a picture** follows from its session, its own or its dataset's. With neither, only staff do.

## Considered Options

- **The hub reads the files.** Rejected: the hub may run where the beamline's storage is not.
- **The sender uploads them over HTTP.** Rejected: it would need an address and a password of its own at the hub, and a second way to retry.
- **Store the picture's id in its dataset.** Rejected: either may come first, and some collections, such as rasters, have no dataset.

## Consequences

- Pictures are about 30 KB each, so the stream and the database carry them easily.
- An older hub drops the messages, so a hub is updated before its senders.

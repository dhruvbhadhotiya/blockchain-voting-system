# Management CLI (`manage.py`)

`manage.py` operates on the storage configured by the same environment
variables as the Flask app (`.env` is loaded, existing process variables win).
Every command accepts `--json` for script-friendly output.

```bash
python manage.py --help
python manage.py <command> --help
```

## Commands

### `init`

```bash
python manage.py init
python manage.py init --json
```

Initialises everything needed for a node:

- creates the node data directory and validator key (`node_key.json`) via
  `NodeService.from_settings`;
- creates the genesis block and append-only chain store if no chain exists;
- creates/migrates the SQLite schema;
- rebuilds the SQLite candidate/election cache from the chain ledger.

Safe to run repeatedly: an existing chain and key are loaded rather than
overwritten. The JSON result includes `created_chain`, paths, `node_id`,
network id, height, tip hash, cumulative work, difficulty, candidate/voter
counts and election status.

### `node-key`

```bash
python manage.py node-key
python manage.py node-key --json
```

Loads the node validator identity from `NODE_DATA_DIR/node_key.json`, creating
it if missing. Prints the public identity only (`node_id`, `public_key`,
`key_path`, `created`); the private key is never printed.

### `mine`

```bash
python manage.py mine
python manage.py mine --minimum-transactions 3 --json
```

Mines all pending mempool transactions into one block through `VotingEngine`
(which also updates the SQLite cache). If fewer than
`--minimum-transactions` (default `1`) are pending, exits successfully with
`"mined": false`. Reports block height/hash, transaction count, pending before
and after, cumulative work and tip hash.

### `validate`

```bash
python manage.py validate
python manage.py validate --json
```

Runs full `validate_chain(..., full=True)` validation: block structure, PoW
target, expected difficulty schedule, merkle roots, signatures, transaction
uniqueness and ledger state transitions. Exits `0` when valid and `1` when the
chain is invalid (the report contains the error message).

### `peers`

```bash
python manage.py peers
python manage.py peers --json
```

Shows the node URL/identity, configured peer URLs, learned node IDs and each
peer's gossip health (`healthy`, `degraded`, `unseen`), failure count and last
error.

### `rebuild-index`

```bash
python manage.py rebuild-index
python manage.py rebuild-index --json
```

Rebuilds the SQLite candidate and election-state cache from the committed chain.
Useful after restoring/replacing chain data or when SQLite is out of sync; the
chain remains the source of truth.

### `simulate-fork`

```bash
python manage.py simulate-fork
python manage.py simulate-fork --json
```

Runs a deterministic, safe fork-resolution demo in a temporary directory; it
never reads or writes the configured production data directory. Two valid
forks sharing a genesis are mined in memory: Fork A has one block, Fork B has
two blocks. A node seeded with Fork A is then asked to adopt Fork B; the
heavier valid chain wins and the node reorgs from height 1 to height 2. The
output reports both forks' heights, tips and cumulative work, the reorg result,
common ancestor height and final chain state.

## Environment variables used

At minimum, the CLI reads the same settings as the server:

- `NODE_DATA_DIR` / `BLOCKCHAIN_PATH` — chain + node key location
- `DATABASE_PATH` — SQLite database path
- `NETWORK_ID`, `NETWORK_TOKEN`, `PEERS`, `MINING_DIFFICULTY`
- `FLASK_SECRET_KEY`, `ADMIN_PASSWORD` — only validated in production mode

See `.env.example` for all variables.

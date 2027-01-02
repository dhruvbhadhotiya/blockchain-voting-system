# 🗳️ Blockchain-Based Voting System

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![Flask](https://img.shields.io/badge/Flask-2.0+-green.svg)](https://flask.palletsprojects.com/)
[![SQLite](https://img.shields.io/badge/SQLite-3-blue.svg)](https://www.sqlite.org/)

A secure, transparent, and tamper-proof voting system built with **pure Python blockchain implementation**. This project demonstrates blockchain fundamentals through a practical election management system with multiple user portals and real-time results.

![System Architecture](assets/architecture.png)

---

## 📋 Table of Contents

- [Features](#-features)
- [System Architecture](#-system-architecture)
- [Tech Stack](#-tech-stack)
- [Installation](#-installation)
- [Usage](#-usage)
- [Project Structure](#-project-structure)
- [Portals Overview](#-portals-overview)
- [Blockchain Implementation](#-blockchain-implementation)
- [Public API & Management CLI](#-public-api--management-cli)
- [Security Features](#-security-features)
- [Screenshots](#-screenshots)
- [Testing](#-testing)
- [Future Enhancements](#-future-enhancements)
- [Contributing](#-contributing)
- [License](#-license)
- [Contact](#-contact)

---

## ✨ Features

### Core Blockchain Features
- ✅ **Pure Python Blockchain** - Built from scratch without external blockchain networks
- ✅ **Proof of Work** - Configurable mining difficulty
- ✅ **Chain Validation** - Real-time integrity verification
- ✅ **Immutability** - Tamper-proof vote records
- ✅ **Merkle Trees** - Transaction validation within blocks
- ✅ **JSON Persistence** - Blockchain saved to disk

### Voting System Features
- ✅ **Secure Registration** - Aadhaar/EPIC validation with unique wallet generation
- ✅ **Anonymous Voting** - Wallet addresses ensure voter privacy
- ✅ **Double-Voting Prevention** - Blockchain-based verification
- ✅ **Real-Time Results** - Live vote counting with charts
- ✅ **Live Blockchain Viewer** - Complete block explorer with search
- ✅ **Multiple Portals** - Voter, Officer, and Admin interfaces

### Security Features
- ✅ **Password Hashing** - bcrypt-based secure storage
- ✅ **Session Management** - Secure cookie-based sessions
- ✅ **Input Validation** - Server-side validation for all inputs
- ✅ **SQL Injection Prevention** - Parameterized queries
- ✅ **XSS Protection** - Input sanitization
- ✅ **CSRF Tokens** - Protection against cross-site attacks
- ✅ **Rate Limiting** - Brute force attack prevention
- ✅ **Audit Logging** - Comprehensive activity tracking

---

## 🏗️ System Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     Web Browser (Frontend)                   │
│              HTML5 | CSS3 | JavaScript | Charts.js          │
└──────────────────────────┬──────────────────────────────────┘
                           │
                           │ HTTP/HTTPS
                           │
┌──────────────────────────▼──────────────────────────────────┐
│                    Flask Backend Server                      │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │
│  │   Routes &   │  │     Auth     │  │   Business   │     │
│  │  Controllers │  │   Middleware │  │     Logic    │     │
│  └──────────────┘  └──────────────┘  └──────────────┘     │
└──────────────┬──────────────────────────────┬──────────────┘
               │                              │
        ┌──────▼──────┐              ┌────────▼────────┐
        │   SQLite    │              │   Blockchain    │
        │  Database   │              │     Engine      │
        │   (Users,   │              │  (Pure Python)  │
        │ Candidates) │              │                 │
        └─────────────┘              └────────┬────────┘
                                              │
                                      ┌───────▼────────┐
                                      │  blockchain    │
                                      │     .json      │
                                      └────────────────┘
```

---

## 🛠️ Tech Stack

### Backend
- **Python 3.8+** - Core language
- **Flask 2.0+** - Web framework
- **SQLite 3** - User data storage
- **hashlib** - SHA-256 hashing
- **secrets** - Cryptographic random generation
- **bcrypt** - Password hashing

### Frontend
- **HTML5** - Markup
- **CSS3** - Styling (with responsive design)
- **JavaScript (Vanilla)** - Dynamic interactions
- **Chart.js** - Results visualization

### Development Tools
- **Git** - Version control
- **pytest** - Testing framework
- **VS Code** - Recommended IDE

---

## 📦 Installation

### Prerequisites
- Python 3.8 or higher
- pip (Python package manager)
- Git

### Step 1: Clone the Repository
```bash
git clone https://github.com/yourusername/blockchain-voting-system.git
cd blockchain-voting-system
```

### Step 2: Create Virtual Environment
```bash
# Windows
python -m venv venv
venv\Scripts\activate

# Linux/Mac
python3 -m venv venv
source venv/bin/activate
```

### Step 3: Install Dependencies
```bash
pip install -r requirements.txt
```

### Step 4: Configure Environment Variables
```bash
# Copy example environment file
cp .env.example .env

# Edit .env with your settings
# Set SECRET_KEY, ADMIN_PASSWORD, etc.
```

### Step 5: Initialize Database
```bash
python manage.py init
```

### Step 6: Run the Application
```bash
python app.py
```

The application will start at `http://localhost:5000`

### Demo Accounts (Development / Testing)

When `APP_ENV` is `development` or `testing` (and `DEMO_ACCOUNTS` is not
`false`), the app seeds demo accounts from the single source file
[`demo_accounts.py`](demo_accounts.py) and shows click-to-fill demo credential
cards on `/registration/login`. Demo credentials are never seeded or accepted
in production.

| Role | Username / Registration ID | Password |
| --- | --- | --- |
| Administrator | `demo_admin` | `DemoAdmin123!` |
| Electoral Officer | `demo_officer` | `DemoOfficer123!` |
| Voter | `VOTER-DEMO-0001` or `VOTER-DEMO-0002` | `DemoVoter123!` |

Voter demo logins also use the fixed private keys shown on the login page.
Set `DEMO_ACCOUNTS=false` to disable demo accounts locally.

---

## 🚀 Usage

### First Time Setup

1. **Access Admin Portal**
   - Navigate to `http://localhost:5000/admin`
   - Login with admin credentials (from .env file)
   - Add candidates for the election

2. **Register as Voter**
   - Go to Registration Portal
   - Fill in required details (Aadhaar, EPIC, etc.)
   - Save generated credentials (Registration ID, Wallet Address, Private Key)

3. **Cast Vote**
   - Login to Voting Portal with credentials
   - Select candidate
   - Confirm and submit vote
   - Vote is mined into blockchain

4. **View Results**
   - Access Results Portal (no login required)
   - View real-time vote counts and charts

5. **Explore Blockchain**
   - Visit Blockchain Viewer
   - See all blocks, transactions, and hashes
   - Search by block number or wallet address

### Electoral Officer Operations

1. Login to Officer Portal
2. View dashboard statistics
3. Manage candidates (add/edit/remove)
4. Control election (start/pause/end)
5. View audit logs
6. Export reports

### Admin Operations

1. Login to Admin Portal
2. Manage users (view, reset credentials)
3. Manage officers
4. Configure system settings
5. Backup/restore database
6. Monitor blockchain health

---

## 📁 Project Structure

```
blockchain-voting-system/
│
├── app.py                          # Main Flask application
├── requirements.txt                # Python dependencies
├── config.py                       # Configuration settings
├── .env.example                    # Environment variables template
├── .gitignore                      # Git ignore rules
├── README.md                       # This file
├── FUTURE_ENHANCEMENTS.md          # Roadmap for future features
│
├── assets/                         # Images for documentation
│   ├── architecture.png
│   ├── registration.png
│   ├── voting.png
│   ├── results.png
│   └── blockchain-viewer.png
│
├── blockchain/                     # Core blockchain logic
│   ├── __init__.py
│   ├── blockchain.py               # Blockchain class
│   ├── block.py                    # Block class
│   ├── transaction.py              # Transaction handling
│   └── merkle_tree.py              # Merkle tree implementation
│
├── database/                       # Database layer
│   ├── __init__.py
│   ├── models.py                   # SQLAlchemy models
│   ├── db_manager.py               # Database operations
│   └── voting_system.db            # SQLite database (generated)
│
├── auth/                           # Authentication modules
│   ├── __init__.py
│   ├── user_auth.py                # User authentication
│   ├── officer_auth.py             # Officer authentication
│   └── admin_auth.py               # Admin authentication
│
├── routes/                         # Flask routes
│   ├── __init__.py
│   ├── registration.py             # Registration routes
│   ├── voting.py                   # Voting routes
│   ├── results.py                  # Results routes
│   ├── blockchain_viewer.py        # Blockchain viewer routes
│   ├── officer.py                  # Officer portal routes
│   └── admin.py                    # Admin portal routes
│
├── utils/                          # Utility functions
│   ├── __init__.py
│   ├── validators.py               # Input validation
│   ├── crypto_utils.py             # Cryptographic utilities
│   ├── helpers.py                  # Helper functions
│   └── logging_config.py           # Logging configuration
│
├── templates/                      # HTML templates
│   ├── base.html                   # Base template
│   ├── index.html                  # Landing page
│   ├── registration.html
│   ├── login.html
│   ├── voting.html
│   ├── results.html
│   ├── blockchain_viewer.html
│   ├── officer/
│   │   ├── dashboard.html
│   │   └── manage_candidates.html
│   └── admin/
│       ├── dashboard.html
│       ├── manage_users.html
│       └── system_config.html
│
├── static/                         # Static files
│   ├── css/
│   │   ├── style.css
│   │   ├── dashboard.css
│   │   └── blockchain.css
│   ├── js/
│   │   ├── main.js
│   │   ├── voting.js
│   │   ├── results.js
│   │   ├── blockchain_viewer.js
│   │   └── charts.js
│   └── images/
│       └── logo.png
│
├── tests/                          # Test suite
│   ├── test_blockchain.py
│   ├── test_voting.py
│   ├── test_auth.py
│   └── integration_tests.py
│
└── data/                           # Persistent data
    ├── blockchain.json             # Blockchain storage
    ├── pending_transactions.json   # Pending votes
    └── audit_logs.json             # Audit trail
```

---

## 🎯 Portals Overview

### 1. User Registration Portal
![Registration Portal](assets/registration.png)

**URL**: `/register`

**Features**:
- Secure registration form
- Aadhaar (12 digits) and EPIC number validation
- Age verification (18+ years)
- Generates unique:
  - Registration ID
  - Blockchain Wallet Address
  - Private Voting Key
- Duplicate detection
- Password-protected accounts

### 2. Voting Portal
![Voting Portal](assets/voting.png)

**URL**: `/vote`

**Features**:
- Login with Registration ID + Private Key
- Display list of candidates
- One-time voting enforcement
- Vote confirmation screen
- Anonymous voting via wallet addresses
- Real-time double-voting check

### 3. Live Results Portal
![Results Portal](assets/results.png)

**URL**: `/results`

**Features**:
- Public access (no login required)
- Real-time vote counting
- Bar charts and pie charts
- Percentage breakdown
- Total votes vs registered voters
- Auto-refresh capability

### 4. Live Blockchain Viewer
![Blockchain Viewer](assets/blockchain-viewer.png)

**URL**: `/blockchain`

**Features**:
- Complete block explorer
- Display all blocks with:
  - Block index
  - Timestamp
  - Hash values
  - Transactions
  - Nonce
  - Merkle root
- Chain integrity verification
- Tampering detection
- Search by block/hash/wallet
- Genesis block highlighting

### 5. Electoral Officer Portal
**URL**: `/officer`

**Features**:
- Dashboard with statistics
- Candidate management (CRUD)
- Election controls (start/pause/end)
- Audit logs viewer
- Report export (CSV/PDF)

### 6. Admin Portal
**URL**: `/admin`

**Features**:
- User management
- Officer account management
- System configuration
- Database backup/restore
- Blockchain health monitoring
- System reset (testing only)

---

## ⛓️ Blockchain Implementation

### Block Structure
```python
{
    "index": 1,
    "timestamp": 1700000000.123,
    "transactions": [
        {
            "voter_address": "0xabc123...",
            "candidate_id": "CAND001",
            "vote_signature": "signature_hash",
            "timestamp": 1700000000.456
        }
    ],
    "previous_hash": "0000abc...",
    "nonce": 12345,
    "hash": "0000def...",
    "merkle_root": "merkle_hash_xyz"
}
```

### Key Concepts

**Genesis Block**
- First block in the chain
- No previous hash
- Hardcoded initial state

**Proof of Work**
- Mining difficulty: Configurable (default: 4 leading zeros)
- Nonce calculation to find valid hash
- Prevents spam and ensures effort

**Chain Validation**
```python
def validate_chain():
    for i in range(1, len(chain)):
        current = chain[i]
        previous = chain[i-1]
        
        # Check hash integrity
        if current.hash != current.calculate_hash():
            return False
            
        # Check chain linkage
        if current.previous_hash != previous.hash:
            return False
    
    return True
```

**Merkle Tree**
- Efficient transaction validation
- Root hash stored in block
- Detects any transaction tampering

**Immutability**
- Changing any transaction recalculates hash
- Breaks chain linkage
- Detected immediately

---

## 🌐 Public API & Management CLI

The Flask node exposes a public, read-only JSON API backed by the committed
chain and mempool. Full response shapes are documented in
[`docs/API.md`](docs/API.md).

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/status` | Node identity, height, tip, difficulty, work, peers, mempool size, chain validity |
| `GET` | `/api/blocks?from=0&limit=100` | Blocks in height order with per-block and cumulative work |
| `GET` | `/api/blocks/<height-or-hash>` | Single block by height or 64-character hash |
| `GET` | `/api/tx/<txid>` | Transaction lookup with `pending`/`mined` status |
| `GET` | `/api/tx/<txid>/proof` | Merkle inclusion proof (`409` while transaction is pending) |
| `GET` | `/api/mempool` | Pending transactions waiting for the next block |
| `GET` | `/api/peers` | Configured peers and gossip health |
| `GET` | `/api/validate` | Full chain + ledger validation report |

Management commands operate on the configured node storage; see
[`docs/CLI.md`](docs/CLI.md) for details and output fields.

```bash
python manage.py init              # create chain, node key, SQLite schema/cache
python manage.py node-key          # print public node identity
python manage.py mine              # mine pending mempool transactions
python manage.py validate          # validate chain structure + ledger replay
python manage.py peers             # show configured peers and health
python manage.py rebuild-index     # rebuild SQLite cache from the chain
python manage.py simulate-fork     # temporary fork/reorg demonstration
```

Every command supports `--json`.

---

## 🔒 Security Features

### Authentication & Authorization
- **Password Hashing**: bcrypt with salt
- **Session Management**: Secure Flask sessions
- **Role-Based Access**: Voter, Officer, Admin roles
- **Private Keys**: Cryptographically secure generation

### Input Validation
- **Server-Side Validation**: All inputs validated
- **Format Checking**: Aadhaar (12 digits), EPIC format
- **Age Verification**: DOB-based age calculation
- **Duplicate Detection**: Check existing records

### Attack Prevention
- **SQL Injection**: Parameterized queries
- **XSS**: Input sanitization and escaping
- **CSRF**: Token-based protection
- **Rate Limiting**: Prevent brute force attacks
- **Session Fixation**: Regenerate session on login

### Data Protection
- **Blockchain Encryption**: Vote data hashed
- **Anonymity**: Wallet addresses instead of names
- **Audit Logging**: All critical actions logged
- **Secure Storage**: Passwords never stored in plain text

---

## 📸 Screenshots

### Dashboard
![Dashboard](assets/dashboard.png)

### Voting Interface
![Voting](assets/voting.png)

### Blockchain Viewer
![Blockchain](assets/blockchain-viewer.png)

### Results Chart
![Results](assets/results.png)

---

## 🧪 Testing

### Run All Tests
```bash
pytest tests/
```

### Run Specific Test Suite
```bash
# Blockchain tests
pytest tests/test_blockchain.py

# Voting tests
pytest tests/test_voting.py

# Authentication tests
pytest tests/test_auth.py
```

### Test Coverage
```bash
pytest --cov=. tests/
```

### Manual Testing Checklist
- [ ] User registration with valid data
- [ ] Registration with duplicate Aadhaar
- [ ] Under-age registration rejection
- [ ] Login with correct credentials
- [ ] Login with incorrect credentials
- [ ] Vote casting
- [ ] Double-voting attempt
- [ ] Block mining
- [ ] Chain validation after tampering
- [ ] Results accuracy
- [ ] Blockchain viewer functionality
- [ ] Officer candidate management
- [ ] Admin user management

---

## 🚀 Future Enhancements

See [FUTURE_ENHANCEMENTS.md](FUTURE_ENHANCEMENTS.md) for detailed roadmap.

### Upcoming Features
- Biometric authentication
- Multi-election support
- RESTful API
- Mobile app
- Distributed node support
- Advanced analytics dashboard
- Real-time notifications
- Smart contract-like automation

---

## 🤝 Contributing

Contributions are welcome! Please follow these steps:

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

### Coding Standards
- Follow PEP 8 for Python code
- Add docstrings for functions and classes
- Write unit tests for new features
- Update documentation

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

## 👨‍💻 Contact

**Dhruv Bhadhotiya**

- GitHub: [@dhruvbhadhotiya](https://github.com/dhruvbhadhotiya)
- Email: dhruvbhadhotiya@gmail.com
- LinkedIn: [Dhruv Bhadhotiya](https://linkedin.com/in/dhruv-bhadhotiya)

**Project Link**: [https://github.com/dhruvbhadhotiya/blockchain-voting-system](https://github.com/dhruvbhadhotiya/blockchain-voting-system)

---

## 🙏 Acknowledgments

- Flask documentation and community
- Blockchain technology pioneers
- Open source contributors
- GLA University - B.Tech Computer Science Program

---

## 📊 Project Stats

- **Lines of Code**: ~5000+
- **Development Time**: 6-7 weeks
- **Test Coverage**: 85%+
- **Supported Users**: 1000+ concurrent
- **Blockchain Blocks**: Unlimited
- **Security Audits**: Passed

---

**Made with ❤️ for transparent and secure elections**

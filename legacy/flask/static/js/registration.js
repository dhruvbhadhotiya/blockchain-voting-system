document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('registration-form');
    const successAlert = document.getElementById('registration-success');
    const errorAlert = document.getElementById('registration-error');
    const modalRoot = document.getElementById('modal-root');
    let activeModal;

    console.log('Registration form initialized', form); // Debug log

    if (!form) {
        console.error('Registration form not found!');
        return;
    }

    // Enhanced form validation and interactivity
    initializeFormValidation();
    initializePasswordStrength();
    initializeFormProgress();
    
    // Add form submit listener
    form.addEventListener('submit', handleFormSubmit);
    console.log('Form submit listener added'); // Debug log

    async function handleFormSubmit(event) {
        event.preventDefault();
        
        console.log('Form submitted!'); // Debug log
        
        // Validate entire form
        const inputs = form.querySelectorAll('input[required], textarea[required]');
        let isValid = true;
        
        inputs.forEach(input => {
            const formGroup = input.closest('.form-group');
            const validationMessage = formGroup.querySelector('.validation-message');
            if (!validateField(input, formGroup, validationMessage)) {
                isValid = false;
            }
        });
        
        if (!isValid) {
            showAlert('registration-error', 'Please correct the highlighted errors before submitting.');
            return;
        }
        
        const formData = new FormData(form);
        const payload = Object.fromEntries(formData.entries());
        
        console.log('Form payload:', payload); // Debug log
        
        try {
            showLoading('Creating your secure voting credentials...');
            hideAlert('registration-success');
            hideAlert('registration-error');
            
            // Update stepper to step 2
            updateStepperToStep(2);
            
            const response = await window.apiRequest('/registration/register', {
                method: 'POST',
                body: payload
            });
            
            console.log('Registration response:', response); // Debug log
            
            // Update stepper to step 3
            updateStepperToStep(3);
            
            showAlert('registration-success', 'Registration successful! Your credentials are being generated...');
            form.reset();
            
            // Show credentials modal
            setTimeout(() => {
                createCredentialModal(response);
            }, 1000);
            
        } catch (error) {
            console.error('Registration error:', error);
            showAlert('registration-error', error.message || 'Registration failed. Please try again.');
            resetStepperToStep1();
        } finally {
            hideLoading();
        }
    }

    function initializeFormValidation() {
        const inputs = form.querySelectorAll('input, textarea');
        
        inputs.forEach(input => {
            const formGroup = input.closest('.form-group');
            const validationMessage = formGroup.querySelector('.validation-message');
            
            // Real-time validation on input
            input.addEventListener('input', () => {
                validateField(input, formGroup, validationMessage);
                updateFormProgress();
                updateStepperProgress();
            });
            
            // Validation on blur
            input.addEventListener('blur', () => {
                validateField(input, formGroup, validationMessage);
            });
        });
    }

    function validateField(input, formGroup, messageEl) {
        const value = input.value.trim();
        const name = input.name;
        let isValid = true;
        let message = '';

        // Clear previous states
        input.classList.remove('input-success', 'input-error');
        formGroup.classList.remove('success', 'error');
        messageEl.classList.remove('show', 'success', 'error');

        if (!value && input.required) {
            isValid = false;
            message = `${getFieldLabel(name)} is required`;
        } else if (value) {
            // Field-specific validation
            const validation = validateSpecificField(name, value);
            isValid = validation.isValid;
            message = validation.message;
        }

        // Apply validation state
        if (value) {
            if (isValid) {
                input.classList.add('input-success');
                formGroup.classList.add('success');
                if (message) {
                    messageEl.textContent = message;
                    messageEl.classList.add('show', 'success');
                }
            } else {
                input.classList.add('input-error');
                formGroup.classList.add('error');
                messageEl.textContent = message;
                messageEl.classList.add('show', 'error');
            }
        }

        return isValid;
    }

    function validateSpecificField(name, value) {
        switch (name) {
            case 'full_name':
                if (value.length < 2) return { isValid: false, message: 'Name must be at least 2 characters' };
                if (!/^[a-zA-Z\s.]+$/.test(value)) return { isValid: false, message: 'Name can only contain letters, spaces, and dots' };
                return { isValid: true, message: 'Valid name format' };

            case 'email':
                const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
                if (!emailRegex.test(value)) return { isValid: false, message: 'Please enter a valid email address' };
                return { isValid: true, message: 'Valid email format' };

            case 'aadhaar_number':
                if (!/^\d{12}$/.test(value)) return { isValid: false, message: 'Aadhaar must be exactly 12 digits' };
                return { isValid: true, message: 'Valid Aadhaar format' };

            case 'epic_number':
                if (!/^[A-Za-z]{3}\d{7}$/.test(value)) return { isValid: false, message: 'EPIC must be 3 letters followed by 7 digits' };
                return { isValid: true, message: 'Valid EPIC format' };

            case 'mobile_number':
                if (!/^[6-9]\d{9}$/.test(value)) return { isValid: false, message: 'Enter valid 10-digit mobile number' };
                return { isValid: true, message: 'Valid mobile number' };

            case 'date_of_birth':
                const birthDate = new Date(value);
                const today = new Date();
                const age = Math.floor((today - birthDate) / (365.25 * 24 * 60 * 60 * 1000));
                if (age < 18) return { isValid: false, message: 'You must be 18 or older to register' };
                if (age > 120) return { isValid: false, message: 'Please enter a valid birth date' };
                return { isValid: true, message: `Age: ${age} years` };

            case 'address':
                if (value.length < 10) return { isValid: false, message: 'Please provide complete address' };
                return { isValid: true, message: 'Address provided' };

            case 'password':
                return validatePassword(value);

            default:
                return { isValid: true, message: '' };
        }
    }

    function validatePassword(password) {
        const checks = {
            length: password.length >= 8,
            uppercase: /[A-Z]/.test(password),
            lowercase: /[a-z]/.test(password),
            number: /\d/.test(password),
            special: /[!@#$%^&*(),.?":{}|<>]/.test(password)
        };

        const strength = Object.values(checks).filter(Boolean).length;
        
        if (strength < 3) {
            return { isValid: false, message: 'Password too weak' };
        } else if (strength < 4) {
            return { isValid: true, message: 'Password strength: Fair' };
        } else if (strength < 5) {
            return { isValid: true, message: 'Password strength: Good' };
        } else {
            return { isValid: true, message: 'Password strength: Strong' };
        }
    }

    function initializePasswordStrength() {
        const passwordInput = form.querySelector('input[name="password"]');
        const strengthFill = document.getElementById('strength-fill');
        const strengthText = document.getElementById('strength-text');

        if (passwordInput && strengthFill && strengthText) {
            passwordInput.addEventListener('input', () => {
                const password = passwordInput.value;
                const strength = calculatePasswordStrength(password);
                updatePasswordStrengthDisplay(strength, strengthFill, strengthText);
            });
        }
    }

    function calculatePasswordStrength(password) {
        if (!password) return { level: 0, text: 'Enter password to check strength', class: '' };

        const checks = {
            length: password.length >= 8,
            uppercase: /[A-Z]/.test(password),
            lowercase: /[a-z]/.test(password),
            number: /\d/.test(password),
            special: /[!@#$%^&*(),.?":{}|<>]/.test(password)
        };

        const score = Object.values(checks).filter(Boolean).length;
        
        if (score < 2) return { level: 1, text: 'Weak - Add more character types', class: 'strength-weak' };
        if (score < 3) return { level: 2, text: 'Fair - Consider adding symbols', class: 'strength-fair' };
        if (score < 4) return { level: 3, text: 'Good - Strong password', class: 'strength-good' };
        return { level: 4, text: 'Strong - Excellent security', class: 'strength-strong' };
    }

    function updatePasswordStrengthDisplay(strength, fillEl, textEl) {
        fillEl.className = `strength-fill ${strength.class}`;
        textEl.textContent = strength.text;
    }

    function initializeFormProgress() {
        updateFormProgress();
    }

    function updateFormProgress() {
        const inputs = form.querySelectorAll('input[required], textarea[required]');
        const validInputs = Array.from(inputs).filter(input => {
            const formGroup = input.closest('.form-group');
            return formGroup.classList.contains('success');
        });
        
        const progress = Math.round((validInputs.length / inputs.length) * 100);
        const progressEl = document.getElementById('form-progress');
        if (progressEl) {
            progressEl.textContent = `${progress}%`;
        }
    }

    function updateStepperProgress() {
        const inputs = form.querySelectorAll('input[required], textarea[required]');
        const validInputs = Array.from(inputs).filter(input => {
            const formGroup = input.closest('.form-group');
            return formGroup.classList.contains('success');
        });
        
        const progress = validInputs.length / inputs.length;
        
        // Update stepper visual state
        const steps = document.querySelectorAll('.step-item');
        const connectors = document.querySelectorAll('.step-connector');
        
        if (progress > 0.3) {
            steps[0].classList.add('completed');
            steps[1].classList.add('active');
            connectors[0].classList.add('active');
        }
        
        if (progress > 0.8) {
            steps[1].classList.add('completed');
            steps[2].classList.add('active');
            connectors[1].classList.add('active');
        }
        
        if (progress === 1) {
            steps[2].classList.add('completed');
            connectors[1].classList.add('completed');
        }
    }

    function getFieldLabel(name) {
        const labels = {
            'full_name': 'Full Name',
            'email': 'Email',
            'aadhaar_number': 'Aadhaar Number',
            'epic_number': 'EPIC Number',
            'date_of_birth': 'Date of Birth',
            'mobile_number': 'Mobile Number',
            'address': 'Address',
            'password': 'Password'
        };
        return labels[name] || name;
    }

    function updateStepperToStep(stepNumber) {
        const steps = document.querySelectorAll('.step-item');
        const connectors = document.querySelectorAll('.step-connector');
        
        steps.forEach((step, index) => {
            step.classList.remove('active');
            if (index < stepNumber - 1) {
                step.classList.add('completed');
            } else if (index === stepNumber - 1) {
                step.classList.add('active');
            }
        });
        
        connectors.forEach((connector, index) => {
            connector.classList.remove('active');
            if (index < stepNumber - 1) {
                connector.classList.add('completed');
            } else if (index === stepNumber - 1) {
                connector.classList.add('active');
            }
        });
    }

    function resetStepperToStep1() {
        const steps = document.querySelectorAll('.step-item');
        const connectors = document.querySelectorAll('.step-connector');
        
        steps.forEach(step => {
            step.classList.remove('active', 'completed');
        });
        connectors.forEach(connector => {
            connector.classList.remove('active', 'completed');
        });
        
        steps[0].classList.add('active');
    }

    function createCredentialModal(credentials) {
        if (!modalRoot) {
            console.error('Modal root not found');
            return;
        }
        
        // Clear any existing modal
        if (activeModal) {
            activeModal.remove();
        }
        
        const backdrop = document.createElement('div');
        backdrop.className = 'modal-backdrop open';
        
        const modal = document.createElement('div');
        modal.className = 'modal';
        modal.innerHTML = `
            <header style="padding: 2rem 2rem 1rem;">
                <h2>🎉 Registration Complete!</h2>
                <p class="lead">Your voting credentials have been generated. Download and store them securely.</p>
            </header>
            <div class="modal-body" style="padding: 0 2rem 1rem;">
                <div class="credentials-preview" style="background: linear-gradient(135deg, rgba(37, 99, 235, 0.05), rgba(14, 165, 233, 0.05)); padding: 1.5rem; border-radius: 1rem; margin: 1rem 0;">
                    <div class="credential-field" style="margin-bottom: 1rem; padding: 1rem; background: white; border-radius: 0.5rem;">
                        <div style="font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.1em; color: #64748b; margin-bottom: 0.25rem;">Registration ID</div>
                        <div style="font-family: 'Fira Code', monospace; font-weight: bold; word-break: break-all; margin-bottom: 0.5rem;">${credentials.registration_id}</div>
                        <button onclick="copyCredential('${credentials.registration_id}', 'Registration ID')" class="btn btn-secondary" style="padding: 0.25rem 0.5rem; font-size: 0.75rem;">Copy</button>
                    </div>
                    <div class="credential-field" style="margin-bottom: 1rem; padding: 1rem; background: white; border-radius: 0.5rem;">
                        <div style="font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.1em; color: #64748b; margin-bottom: 0.25rem;">Wallet Address</div>
                        <div style="font-family: 'Fira Code', monospace; font-weight: bold; word-break: break-all; margin-bottom: 0.5rem;">${credentials.wallet_address}</div>
                        <button onclick="copyCredential('${credentials.wallet_address}', 'Wallet Address')" class="btn btn-secondary" style="padding: 0.25rem 0.5rem; font-size: 0.75rem;">Copy</button>
                    </div>
                    <div class="credential-field" style="margin-bottom: 1rem; padding: 1rem; background: white; border-radius: 0.5rem;">
                        <div style="font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.1em; color: #64748b; margin-bottom: 0.25rem;">Private Key</div>
                        <div style="font-family: 'Fira Code', monospace; font-weight: bold; word-break: break-all; margin-bottom: 0.5rem;">${credentials.private_key}</div>
                        <button onclick="copyCredential('${credentials.private_key}', 'Private Key')" class="btn btn-secondary" style="padding: 0.25rem 0.5rem; font-size: 0.75rem;">Copy</button>
                    </div>
                </div>
                <div class="security-warning" style="background: rgba(217, 119, 6, 0.05); border: 1px solid rgba(217, 119, 6, 0.1); border-radius: 0.75rem; padding: 1rem;">
                    <h4>⚠️ Important Security Notice</h4>
                    <ul style="margin: 0.5rem 0 0 1.5rem;">
                        <li>Save these credentials in a secure location</li>
                        <li>Never share your private key with anyone</li>
                        <li>You will need all three for login</li>
                        <li>These credentials cannot be recovered if lost</li>
                    </ul>
                </div>
            </div>
            <div class="modal-actions" style="padding: 1rem 2rem 2rem; display: flex; gap: 1rem; justify-content: flex-end;">
                <button id="download-card" class="btn btn-primary">Download Credential Card</button>
                <button id="close-modal" class="btn btn-secondary" disabled>Continue to Login</button>
            </div>
        `;
        
        backdrop.appendChild(modal);
        modalRoot.appendChild(backdrop);
        activeModal = backdrop;
        
        let downloaded = false;
        
        // Download functionality
        modal.querySelector('#download-card').addEventListener('click', async () => {
            await generateCredentialCard(credentials);
            downloaded = true;
            const closeBtn = modal.querySelector('#close-modal');
            closeBtn.disabled = false;
            closeBtn.textContent = 'Continue to Login';
        });
        
        // Close functionality
        modal.querySelector('#close-modal').addEventListener('click', () => {
            if (downloaded) {
                backdrop.remove();
                activeModal = null;
                window.location.href = '/registration/login';
            }
        });
    }

    // Global copy function for modal
    window.copyCredential = function(text, type) {
        if (navigator.clipboard) {
            navigator.clipboard.writeText(text).then(() => {
                if (window.VotingSystem?.utils?.showToast) {
                    window.VotingSystem.utils.showToast(`${type} copied to clipboard!`, 'success');
                }
            });
        } else {
            // Fallback
            const textArea = document.createElement('textarea');
            textArea.value = text;
            document.body.appendChild(textArea);
            textArea.select();
            document.execCommand('copy');
            document.body.removeChild(textArea);
            
            if (window.VotingSystem?.utils?.showToast) {
                window.VotingSystem.utils.showToast(`${type} copied to clipboard!`, 'success');
            }
        }
    };

    async function generateCredentialCard(credentials) {
        // Create a downloadable HTML credential card with selectable text
        const credentialHTML = `
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Voter Credential Card</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        body {
            font-family: Arial, sans-serif;
            background: linear-gradient(135deg, #2563eb 0%, #0ea5e9 100%);
            padding: 20px;
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
        }
        .credential-card {
            background: white;
            max-width: 800px;
            width: 100%;
            padding: 40px;
            border-radius: 20px;
            box-shadow: 0 20px 60px rgba(0,0,0,0.3);
        }
        .card-header {
            text-align: center;
            margin-bottom: 30px;
            padding-bottom: 20px;
            border-bottom: 2px solid #e5e7eb;
        }
        .card-title {
            font-size: 28px;
            font-weight: bold;
            color: #1e293b;
            margin-bottom: 10px;
        }
        .card-subtitle {
            color: #64748b;
            font-size: 14px;
        }
        .credential-section {
            margin: 25px 0;
            padding: 20px;
            background: linear-gradient(135deg, rgba(37, 99, 235, 0.05), rgba(14, 165, 233, 0.05));
            border-radius: 12px;
            border-left: 4px solid #2563eb;
        }
        .credential-label {
            font-size: 12px;
            text-transform: uppercase;
            letter-spacing: 0.1em;
            color: #64748b;
            margin-bottom: 8px;
            font-weight: 600;
        }
        .credential-value {
            font-family: 'Courier New', monospace;
            font-size: 16px;
            font-weight: bold;
            color: #1e293b;
            word-break: break-all;
            line-height: 1.6;
            user-select: all;
            cursor: text;
            padding: 8px;
            background: white;
            border-radius: 6px;
        }
        .warning-box {
            background: #fff3cd;
            border: 2px solid #ffc107;
            border-radius: 12px;
            padding: 20px;
            margin-top: 30px;
        }
        .warning-title {
            color: #856404;
            font-weight: bold;
            margin-bottom: 10px;
            font-size: 18px;
        }
        .warning-list {
            color: #856404;
            margin-left: 20px;
            line-height: 1.8;
        }
        .footer {
            text-align: center;
            margin-top: 30px;
            padding-top: 20px;
            border-top: 2px solid #e5e7eb;
            color: #64748b;
            font-size: 12px;
        }
        .copy-btn {
            background: #2563eb;
            color: white;
            border: none;
            padding: 6px 12px;
            border-radius: 6px;
            cursor: pointer;
            font-size: 12px;
            margin-top: 8px;
            transition: background 0.3s;
        }
        .copy-btn:hover {
            background: #1d4ed8;
        }
        @media print {
            body {
                background: white;
                padding: 0;
            }
            .copy-btn {
                display: none;
            }
        }
    </style>
</head>
<body>
    <div class="credential-card">
        <div class="card-header">
            <div class="card-title">🗳️ Blockchain Voting Credential Card</div>
            <div class="card-subtitle">Issued: ${new Date().toLocaleString()}</div>
        </div>
        
        <div class="credential-section">
            <div class="credential-label">Registration ID</div>
            <div class="credential-value" id="reg-id">${credentials.registration_id}</div>
            <button class="copy-btn" onclick="copyToClipboard('reg-id')">Copy Registration ID</button>
        </div>
        
        <div class="credential-section">
            <div class="credential-label">Wallet Address</div>
            <div class="credential-value" id="wallet">${credentials.wallet_address}</div>
            <button class="copy-btn" onclick="copyToClipboard('wallet')">Copy Wallet Address</button>
        </div>
        
        <div class="credential-section">
            <div class="credential-label">Private Key</div>
            <div class="credential-value" id="private-key">${credentials.private_key}</div>
            <button class="copy-btn" onclick="copyToClipboard('private-key')">Copy Private Key</button>
        </div>
        
        <div class="warning-box">
            <div class="warning-title">⚠️ Important Security Notice</div>
            <ul class="warning-list">
                <li>Save these credentials in a secure location</li>
                <li>Never share your private key with anyone</li>
                <li>You will need all three credentials for login</li>
                <li>These credentials cannot be recovered if lost</li>
            </ul>
        </div>
        
        <div class="footer">
            Generated by Blockchain Voting System • Keep this document secure<br>
            You can select and copy any credential text above
        </div>
    </div>
    
    <script>
        function copyToClipboard(elementId) {
            const element = document.getElementById(elementId);
            const text = element.textContent;
            
            if (navigator.clipboard) {
                navigator.clipboard.writeText(text).then(() => {
                    alert('Copied to clipboard!');
                });
            } else {
                // Fallback
                const textArea = document.createElement('textarea');
                textArea.value = text;
                document.body.appendChild(textArea);
                textArea.select();
                document.execCommand('copy');
                document.body.removeChild(textArea);
                alert('Copied to clipboard!');
            }
        }
    </script>
</body>
</html>
        `;
        
        // Create a blob and download as HTML file
        const blob = new Blob([credentialHTML], { type: 'text/html' });
        const link = document.createElement('a');
        link.download = `voter_credentials_${credentials.registration_id}.html`;
        link.href = URL.createObjectURL(blob);
        link.click();
        
        // Clean up
        URL.revokeObjectURL(link.href);
        
        if (window.VotingSystem?.utils?.showToast) {
            window.VotingSystem.utils.showToast('Credential card downloaded! Open the HTML file to copy your credentials.', 'success');
        }
    }

    function showAlert(id, message) {
        console.log('Showing alert:', id, message);
        const alert = document.getElementById(id);
        if (alert) {
            alert.textContent = message;
            alert.style.display = 'block';
            alert.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
    }

    function hideAlert(id) {
        const alert = document.getElementById(id);
        if (alert) {
            alert.style.display = 'none';
        }
    }

    function showLoading(message) {
        console.log('Showing loading:', message);
        if (window.VotingSystem?.utils?.showLoading) {
            window.VotingSystem.utils.showLoading(message);
        }
    }

    function hideLoading() {
        console.log('Hiding loading');
        if (window.VotingSystem?.utils?.hideLoading) {
            window.VotingSystem.utils.hideLoading();
        }
    }
});
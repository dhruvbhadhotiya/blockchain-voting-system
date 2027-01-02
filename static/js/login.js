document.addEventListener('DOMContentLoaded', () => {
    const voterForm = document.getElementById('voter-login-form');
    const portalForm = document.getElementById('portal-login-form');
    
    console.log('Login forms initialized:', { voterForm, portalForm }); // Debug log
    
    if (!voterForm || !portalForm) {
        console.error('Login forms not found!');
        return;
    }

    // Initialize interactive features
    initializePasswordToggles();
    initializeRoleSelector();
    initializeFormEnhancements();
    initializeDemoAccounts();
    
    // Add form submit listeners
    voterForm.addEventListener('submit', handleVoterLogin);
    portalForm.addEventListener('submit', handlePortalLogin);
    
    console.log('Form submit listeners added'); // Debug log
    
    // Logout handlers
    const voterLogoutBtn = document.getElementById('voter-logout');
    const portalLogoutBtn = document.getElementById('portal-logout');
    
    if (voterLogoutBtn) {
        voterLogoutBtn.addEventListener('click', handleVoterLogout);
    }
    
    if (portalLogoutBtn) {
        portalLogoutBtn.addEventListener('click', handlePortalLogout);
    }

    function initializePasswordToggles() {
        const toggleButtons = document.querySelectorAll('.password-toggle');
        
        toggleButtons.forEach(button => {
            button.addEventListener('click', () => {
                const targetInput = button.closest('.input-group').querySelector('input[type="password"], input[type="text"]');
                
                if (targetInput) {
                    const isPassword = targetInput.type === 'password';
                    targetInput.type = isPassword ? 'text' : 'password';
                    
                    // Update icon
                    const icon = button.querySelector('svg');
                    if (isPassword) {
                        icon.innerHTML = `
                            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13.875 18.825A10.05 10.05 0 0112 19c-4.478 0-8.268-2.943-9.543-7a9.97 9.97 0 011.563-3.029m5.858.908a3 3 0 114.243 4.243M9.878 9.878l4.242 4.242M9.878 9.878L3 3m6.878 6.878L12 12m-3-3l6.364 6.364M21 21l-6.364-6.364"/>
                        `;
                    } else {
                        icon.innerHTML = `
                            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/>
                            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z"/>
                        `;
                    }
                }
            });
        });
    }

    function initializeRoleSelector() {
        const roleOptions = document.querySelectorAll('.role-option');
        const roleInput = document.querySelector('input[name="role"]');
        const loginText = document.getElementById('login-text');
        
        roleOptions.forEach(option => {
            option.addEventListener('click', () => {
                // Update active state
                roleOptions.forEach(opt => opt.classList.remove('active'));
                option.classList.add('active');
                
                // Update form
                const role = option.dataset.role;
                roleInput.value = role;
                loginText.textContent = `Login as ${role === 'officer' ? 'Officer' : 'Administrator'}`;
                
                console.log('Role selected:', role); // Debug log
            });
        });
    }

    function initializeFormEnhancements() {
        // Add input validation styling
        const inputs = document.querySelectorAll('.form-input');
        inputs.forEach(input => {
            input.addEventListener('focus', () => {
                input.closest('.input-group')?.classList.add('focused');
            });
            
            input.addEventListener('blur', () => {
                input.closest('.input-group')?.classList.remove('focused');
                validateInput(input);
            });
            
            input.addEventListener('input', () => {
                clearInputError(input);
            });
        });
    }

    function initializeDemoAccounts() {
        const dataElement = document.getElementById('demo-accounts-data');
        if (!dataElement) {
            return;
        }

        let accounts = [];
        try {
            accounts = JSON.parse(dataElement.textContent || '[]');
        } catch (error) {
            console.error('Unable to parse demo accounts:', error);
            return;
        }

        const cards = document.querySelectorAll('[data-demo-index]');
        cards.forEach(card => {
            card.addEventListener('click', () => {
                const account = accounts[Number(card.dataset.demoIndex)];
                if (!account) {
                    return;
                }

                cards.forEach(item => item.classList.remove('is-selected'));
                card.classList.add('is-selected');

                if (account.role === 'voter') {
                    fillFormFields(voterForm, {
                        registration_id: account.registration_id,
                        password: account.password,
                        private_key: account.private_key
                    });
                    hideAlert('voter-error');
                    showAlert(
                        'voter-success',
                        `Demo voter filled (${account.label}). Click "Login as Voter".`
                    );
                    voterForm.scrollIntoView({ behavior: 'smooth', block: 'center' });
                    return;
                }

                const role = account.role === 'admin' ? 'admin' : 'officer';
                const roleOption = document.querySelector(`.role-option[data-role="${role}"]`);
                if (roleOption) {
                    roleOption.click();
                }
                fillFormFields(portalForm, {
                    username: account.username,
                    password: account.password
                });
                hideAlert('portal-error');
                showAlert(
                    'portal-success',
                    `Demo ${role} filled (${account.label}). Click "Login as ${role === 'admin' ? 'Administrator' : 'Officer'}".`
                );
                portalForm.scrollIntoView({ behavior: 'smooth', block: 'center' });
            });
        });
    }

    function fillFormFields(form, values) {
        Object.entries(values).forEach(([name, value]) => {
            const input = form.querySelector(`[name="${name}"]`);
            if (!input) {
                return;
            }
            input.value = value ?? '';
            clearInputError(input);
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.dispatchEvent(new Event('change', { bubbles: true }));
        });
    }

    async function handleVoterLogin(event) {
        event.preventDefault();
        
        console.log('Voter login submitted!'); // Debug log
        
        const formData = new FormData(voterForm);
        const payload = Object.fromEntries(formData.entries());
        
        console.log('Voter login payload:', payload); // Debug log
        
        // Validate form
        const inputs = voterForm.querySelectorAll('input[required]');
        let isValid = true;
        inputs.forEach(input => {
            if (!validateInput(input)) {
                isValid = false;
            }
        });
        
        if (!isValid) {
            console.log('Voter form validation failed'); // Debug log
            return;
        }
        
        try {
            showLoading('Authenticating...');
            hideAlert('voter-success');
            hideAlert('voter-error');
            
            const response = await window.apiRequest('/registration/login', {
                method: 'POST',
                body: payload
            });
            
            console.log('Voter login response:', response); // Debug log
            
            showAlert('voter-success', response.message || 'Login successful');
            
            if (response.redirect_url) {
                setTimeout(() => {
                    window.location.href = response.redirect_url;
                }, 1500);
            }
            
        } catch (error) {
            console.error('Voter login error:', error);
            showAlert('voter-error', error.message || 'Login failed');
        } finally {
            hideLoading();
        }
    }

    async function handlePortalLogin(event) {
        event.preventDefault();
        
        console.log('Portal login submitted!'); // Debug log
        
        const formData = new FormData(portalForm);
        const role = formData.get('role');
        const payload = {
            username: formData.get('username'),
            password: formData.get('password')
        };
        
        console.log('Portal login payload:', payload, 'Role:', role); // Debug log
        
        // Validate form
        const inputs = portalForm.querySelectorAll('input[required]');
        let isValid = true;
        inputs.forEach(input => {
            if (!validateInput(input)) {
                isValid = false;
            }
        });
        
        if (!isValid) {
            console.log('Portal form validation failed'); // Debug log
            return;
        }
        
        try {
            showLoading('Authenticating...');
            hideAlert('portal-success');
            hideAlert('portal-error');
            
            const response = await window.apiRequest(`/${role}/login`, {
                method: 'POST',
                body: payload
            });
            
            console.log('Portal login response:', response); // Debug log
            
            showAlert('portal-success', response.message || `${role} login successful`);
            
            if (response.redirect_url) {
                setTimeout(() => {
                    window.location.href = response.redirect_url;
                }, 1500);
            }
            
        } catch (error) {
            console.error('Portal login error:', error);
            showAlert('portal-error', error.message || 'Login failed');
        } finally {
            hideLoading();
        }
    }

    function validateInput(input) {
        const value = input.value.trim();
        const name = input.name;
        
        if (!value && input.required) {
            showInputError(input, `${getFieldLabel(name)} is required`);
            return false;
        }
        
        // Specific validation
        if (name === 'registration_id' && value && !value.startsWith('VOTER-')) {
            showInputError(input, 'Registration ID must start with VOTER-');
            return false;
        }
        
        clearInputError(input);
        return true;
    }

    function showInputError(input, message) {
        input.classList.add('input-error');
        
        let errorEl = input.closest('.form-group').querySelector('.input-error-msg');
        if (!errorEl) {
            errorEl = document.createElement('div');
            errorEl.className = 'input-error-msg';
            input.closest('.form-group').appendChild(errorEl);
        }
        errorEl.textContent = message;
        errorEl.style.display = 'block';
    }

    function clearInputError(input) {
        input.classList.remove('input-error');
        const errorEl = input.closest('.form-group').querySelector('.input-error-msg');
        if (errorEl) {
            errorEl.style.display = 'none';
        }
    }

    function getFieldLabel(name) {
        const labels = {
            'registration_id': 'Registration ID',
            'password': 'Password',
            'private_key': 'Private Key',
            'username': 'Username'
        };
        return labels[name] || name;
    }

    async function handleVoterLogout() {
        try {
            showLoading('Logging out...');
            await window.apiRequest('/registration/logout', { method: 'POST' });
            showAlert('voter-success', 'Logged out successfully');
            voterForm.reset();
            setTimeout(() => {
                window.location.href = '/';
            }, 1000);
        } catch (error) {
            console.error('Voter logout error:', error);
            showAlert('voter-error', 'Logout failed');
        } finally {
            hideLoading();
        }
    }

    async function handlePortalLogout() {
        const role = document.querySelector('input[name="role"]').value;
        try {
            showLoading('Logging out...');
            await window.apiRequest(`/${role}/logout`, { method: 'POST' });
            showAlert('portal-success', `${role} logged out successfully`);
            portalForm.reset();
            setTimeout(() => {
                window.location.href = '/';
            }, 1000);
        } catch (error) {
            console.error('Portal logout error:', error);
            showAlert('portal-error', 'Logout failed');
        } finally {
            hideLoading();
        }
    }

    function showAlert(id, message) {
        console.log('Showing alert:', id, message);
        const alert = document.getElementById(id);
        if (alert) {
            alert.textContent = message;
            alert.style.display = 'block';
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

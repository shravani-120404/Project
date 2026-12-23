document.addEventListener('DOMContentLoaded', () => {

    const emailRegex = /^[a-z0-9._%+-]+@(gmail\.com|yahoo\.com|outlook\.com|hotmail\.com)$/;
	
    // ===== LOGIN =====
    const loginForm = document.getElementById('loginForm');


    if (loginForm) {
        loginForm.addEventListener('submit', (e) => {
            e.preventDefault();


            const email = document.getElementById('username').value;
            const password = document.getElementById('password')?.value || "123";

            if (!emailRegex.test(email)) {
                alert('Enter valid email');
                return;
            }

            // Fetch users from localStorage
            const users = JSON.parse(localStorage.getItem('users')) || [];
            const user = users.find(u => u.email === email && u.password === password);

            if (user) {
                localStorage.setItem("user_id", user.id);
                localStorage.setItem("username", email.split('@')[0]);
                window.location.href = "dashboard.html";
            } else {
                alert("Invalid credentials or user not found. Try registering!");
            }
        });
    }
	function payNow(amount) {
		fetch("http://127.0.0.1:8082/create_order", {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ amount: amount * 100 })  // convert to paise
		})
		.then(res => res.json())
		.then(orderData => {
			var options = {
				key: "rzp_test_Sb2dBaPnpbC1Wk",
				amount: orderData.amount,
				currency: "INR",
				name: "Bus Pass System",
				description: "Test Payment",
				order_id: orderData.id,
				prefill: {
					name: "Test User",
					email: "test@test.com",
					contact: "9999999999"
				},
				handler: function (response) {
					console.log("Payment Success:", response);
					alert("Payment Successful! ID: " + response.razorpay_payment_id);
				},
				theme: { color: "#2563eb" }
			};
			var rzp1 = new Razorpay(options);
			rzp1.open();
		})
		.catch(err => console.error(err));
	}

    // ===== REGISTER =====
    const registerForm = document.getElementById('registerForm');

    if (registerForm) {
        registerForm.addEventListener('submit', (e) => {
            e.preventDefault();

            const email = document.getElementById('regEmail').value;
            const password = document.getElementById('regPassword')?.value || "123";

            if (!emailRegex.test(email)) {
                alert('Enter valid email');
                return;
            }

            // Fetch existing users
            const users = JSON.parse(localStorage.getItem('users')) || [];
            if (users.find(u => u.email === email)) {
                alert("User already exists!");
                return;
            }

            const newUser = {
                id: Date.now(),
                email,
                password,
                username: email.split('@')[0]
            };

            users.push(newUser);
            localStorage.setItem('users', JSON.stringify(users));

            alert("Registered successfully! Now login.");
            toggleForms();
        });
    }

});

// ===== TOGGLE FORMS =====
function toggleForms() {
    const loginCard = document.getElementById('loginCard');
    const registerCard = document.getElementById('registerCard');

    if (loginCard && registerCard) {
        loginCard.classList.toggle('hidden');
        registerCard.classList.toggle('hidden');
    }
}

// ===== STORE PASS TYPE =====
function setPassType(type) {
    localStorage.setItem('selectedPassType', type);
}
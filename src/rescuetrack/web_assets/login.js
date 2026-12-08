"use strict";

const form = document.querySelector("#login-form");
const loginButton = form.querySelector("button");
const loginError = document.querySelector("#login-error");
const username = document.querySelector("#login-username");
const password = document.querySelector("#login-password");

document.documentElement.dataset.theme = localStorage.getItem("rescuetrack-theme") === "light" ? "light" : "dark";

form.addEventListener("submit", async event => {
    event.preventDefault();
    if (loginButton.disabled) return;
    loginButton.disabled = true;
    loginError.textContent = "";
    try {
        const response = await fetch("/api/login", {
            method: "POST",
            headers: {"Content-Type": "application/json", "X-RescueTrack": "1"},
            body: JSON.stringify({username: username.value, password: password.value}),
        });
        if (!response.ok) {
            loginError.textContent = (await response.json()).error;
            password.select();
            return;
        }
        password.value = "";
        window.location.replace("/");
    } catch {
        loginError.textContent = "Connessione al server non disponibile.";
    } finally {
        loginButton.disabled = false;
    }
});

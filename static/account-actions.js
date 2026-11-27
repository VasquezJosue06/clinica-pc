const dialog = document.querySelector('#confirm-account-action');
const title = dialog.querySelector('#account-action-title');
const accountName = dialog.querySelector('#account-action-name');
const effect = dialog.querySelector('#account-action-effect');
const action = dialog.querySelector('input[name="action"]');
const accountId = dialog.querySelector('input[name="user"]');
const confirm = dialog.querySelector('#account-action-confirm');

for (const button of document.querySelectorAll('[data-account-action]')) {
    button.addEventListener('click', () => {
        const reactivating = button.dataset.accountAction === 'reactivate';
        const label = reactivating ? 'Reactivar' : 'Desactivar';
        title.textContent = `¿Seguro que quiere ${label.toLowerCase()} esta cuenta?`;
        accountName.textContent = button.dataset.accountName;
        effect.textContent = reactivating ? 'recuperará el acceso al sistema.' : 'perderá el acceso al sistema.';
        action.value = button.dataset.accountAction;
        accountId.value = button.dataset.accountId;
        confirm.textContent = label;
        confirm.className = reactivating ? 'positive' : 'danger';
        dialog.showModal();
    });
}

<?php

/**
 * Family Health History - record illnesses in the family tree and sum them up as a family health history.
 *
 * Installation: copy this folder to modules_v4/family-health. The webtrees core stays unchanged.
 * The module class lies next to this file, its parts under src/.
 */

declare(strict_types=1);

namespace FamilyHealth;

use Fisharebest\Webtrees\Auth;
use Fisharebest\Webtrees\FlashMessages;
use Fisharebest\Webtrees\Session;
use Fisharebest\Webtrees\Webtrees;
use Throwable;

use function array_column;
use function in_array;
use function is_array;
use function is_file;
use function is_string;
use function spl_autoload_register;
use function str_starts_with;
use function strlen;
use function substr;
use function version_compare;

// This version is for webtrees 2.2. Its code would crash webtrees 2.3, so there it stays inactive
// and asks administrators to update it.
if (version_compare(Webtrees::VERSION, '2.3.0-dev', '>=')) {
    try {
        if (Auth::isAdmin()) {
            // Modules load before webtrees sets up its translations, so take the language from the session.
            $language = Session::get('language');

            if (!is_string($language)) {
                $language = Auth::user()->getPreference('language');
            }

            $message = str_starts_with($language, 'de')
                ? 'Family Health History 0.2.1 funktioniert nicht mit webtrees ' . Webtrees::VERSION . ' und ist deshalb ausgeschaltet. Bitte aktualisiere das Modul auf Version 1.0 oder neuer.'
                : 'Family Health History 0.2.1 does not work with webtrees ' . Webtrees::VERSION . ' and has been switched off. Please update the module to version 1.0 or later.';
            $pending = Session::get('flash_messages');

            if (!is_array($pending) || !in_array($message, array_column($pending, 'text'), true)) {
                FlashMessages::addMessage($message, 'warning');
            }
        }
    } catch (Throwable) {
        // No session, e.g. on the command line.
    }

    return null;
}

spl_autoload_register(static function (string $class): void {
    $prefix = __NAMESPACE__ . '\\';

    if (str_starts_with($class, $prefix)) {
        $file = __DIR__ . '/src/' . substr($class, strlen($prefix)) . '.php';

        if (is_file($file)) {
            require $file;
        }
    }
});

require_once __DIR__ . '/FamilyHealthModule.php';

return new FamilyHealthModule();

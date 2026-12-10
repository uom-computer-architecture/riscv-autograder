<?php
/**
 * Runs every CodeRunner question's sample answer against its own test cases,
 * through the real Jobe sandbox, and reports pass/fail per question.
 *
 *   docker compose exec -T docker-moodle-app php /scripts/validate_questions.php
 *
 * This is the CLI equivalent of ticking "Validate on save" on every question,
 * and it is the only check that exercises the whole path: Moodle -> CodeRunner
 * -> Twig -> Jobe -> runguard -> ripes-cli. scripts/smoke_test.sh deliberately
 * does not go through runguard, and an environment-dependent bug (Jobe strips
 * the environment before running a job) is invisible to it -- that class of
 * failure has bitten this project before, which is why this exists.
 *
 * It uses CodeRunner's own bulk tester so the verdict comes from the same code
 * the web UI uses. load_and_test_question() is private, hence the reflection --
 * the alternative is run_tests(), which renders HTML and wants a configured
 * $OUTPUT/$PAGE that a CLI script does not have.
 */

define('CLI_SCRIPT', true);
require('/var/www/html/config.php');
require_once($CFG->libdir . '/questionlib.php');

\core\session\manager::set_user(get_admin());

$context = context_system::instance();

// includeprototypes = 0: a prototype is a base class, not an answerable
// question, and has no sample answer to validate.
$questions = \qtype_coderunner\bulk_tester::get_all_coderunner_questions_in_context(
    $context->id, 0);

if (!$questions) {
    fwrite(STDERR, "no CodeRunner questions found in the system context\n");
    exit(1);
}

$tester = new \qtype_coderunner\bulk_tester($context);
$method = new ReflectionMethod(\qtype_coderunner\bulk_tester::class, 'load_and_test_question');
$method->setAccessible(true);

$passes = 0;
$failures = [];

foreach ($questions as $q) {
    $start = microtime(true);
    try {
        [$status, $message] = $method->invoke($tester, $q->questionid ?? $q->id);
    } catch (Throwable $e) {
        $status = 'exception';
        $message = get_class($e) . ': ' . $e->getMessage();
    }
    $elapsed = microtime(true) - $start;

    // Compare against the class constant, not the string "pass": bulk_tester
    // returns self::PASS / self::FAIL / self::MISSINGANSWER / self::EXCEPTION,
    // whose values are not what the docblock's wording suggests.
    printf("%-14s %-52s %5.1fs\n", (string) $status, $q->name, $elapsed);
    if ($status === \qtype_coderunner\bulk_tester::PASS) {
        $passes++;
    } else {
        $failures[$q->name] = strip_tags($message);
    }
}

printf("\n%d/%d passed\n", $passes, count($questions));

foreach ($failures as $name => $message) {
    echo "\n--- $name ---\n" . trim($message) . "\n";
}

exit($failures ? 1 : 0);

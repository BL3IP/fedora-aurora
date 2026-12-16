/* SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include <adwaita.h>
#include <glib/gi18n.h>

#define CLICK_HELPER "/usr/libexec/aurora-trackpad-click"
static const char *const click_levels[] = {"light", "medium", "firm", NULL};

static void
click_level_changed (AdwComboRow *row, GParamSpec *pspec, gpointer data);
static void
click_level_refresh (AdwComboRow *row);

static void
click_level_read (GObject *source, GAsyncResult *result, gpointer data)
{
    g_autoptr (AdwComboRow) row = data;
    GSubprocess *helper = G_SUBPROCESS (source);
    g_autofree char *level = NULL;
    guint selected = 0;

    if (!g_subprocess_communicate_utf8_finish (helper, result, &level, NULL, NULL) ||
        !g_subprocess_get_successful (helper) || !level)
        g_clear_pointer (&level, g_free);

    if (level)
        g_strchomp (level);
    while (click_levels[selected] && g_strcmp0 (click_levels[selected], level) != 0)
        selected++;

    if (click_levels[selected]) {
        g_signal_handlers_block_by_func (row, click_level_changed, NULL);
        adw_combo_row_set_selected (row, selected);
        g_signal_handlers_unblock_by_func (row, click_level_changed, NULL);
        gtk_widget_set_visible (GTK_WIDGET (row), TRUE);
    } else {
        gtk_widget_set_visible (GTK_WIDGET (row), FALSE);
    }
    gtk_widget_set_sensitive (GTK_WIDGET (row), TRUE);
    if (g_object_steal_data (G_OBJECT (row), "click-refresh-pending"))
        click_level_refresh (row);
}

/* Probe without privileges. The kernel exports one setting for the host,
 * so show the live value, including changes from another login. */
static void
click_level_refresh (AdwComboRow *row)
{
    g_autoptr (GSubprocess) helper = NULL;

    if (!gtk_widget_get_sensitive (GTK_WIDGET (row))) {
        /* A hardware event arrived while the previous probe was in flight. */
        g_object_set_data (G_OBJECT (row), "click-refresh-pending", GINT_TO_POINTER (1));
        return;
    }
    g_object_set_data (G_OBJECT (row), "click-refresh-pending", NULL);

    helper = g_subprocess_new (G_SUBPROCESS_FLAGS_STDOUT_PIPE | G_SUBPROCESS_FLAGS_STDERR_SILENCE,
                               NULL, CLICK_HELPER, NULL);
    if (!helper) {
        gtk_widget_set_visible (GTK_WIDGET (row), FALSE);
        return;
    }
    gtk_widget_set_sensitive (GTK_WIDGET (row), FALSE);
    g_subprocess_communicate_utf8_async (helper, NULL, NULL, click_level_read, g_object_ref (row));
}

static void
click_level_finish (AdwComboRow *row, gboolean success)
{
    adw_action_row_set_subtitle (ADW_ACTION_ROW (row),
                                 success ? _("Applies to all users") : _("Could not change the click level"));
    gtk_widget_set_sensitive (GTK_WIDGET (row), TRUE);
    click_level_refresh (row);
}

static void
click_level_written (GObject *source, GAsyncResult *result, gpointer data)
{
    g_autoptr (AdwComboRow) row = data;

    click_level_finish (row, g_subprocess_wait_check_finish (G_SUBPROCESS (source), result, NULL));
}

static void
click_level_changed (AdwComboRow *row, GParamSpec *pspec, gpointer data)
{
    guint selected = adw_combo_row_get_selected (row);
    g_autoptr (GSubprocess) helper = NULL;

    if (selected >= G_N_ELEMENTS (click_levels) - 1 || !gtk_widget_get_sensitive (GTK_WIDGET (row)))
        return;

    gtk_widget_set_sensitive (GTK_WIDGET (row), FALSE);
    helper = g_subprocess_new (G_SUBPROCESS_FLAGS_NONE, NULL, "/usr/bin/pkexec", "--disable-internal-agent",
                               CLICK_HELPER, click_levels[selected], NULL);
    if (!helper) {
        click_level_finish (row, FALSE);
        return;
    }
    g_subprocess_wait_check_async (helper, NULL, click_level_written, g_object_ref (row));
}
